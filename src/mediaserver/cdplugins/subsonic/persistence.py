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
import os
import secrets
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable
from enum import Enum
from typing import Any, NamedTuple

import datetime_util
import sqlhelper
import sqlite3util
import upmplgutils
from keyvaluecaching import (
    KeyValueCacheColumnName,
    KeyValueItem,
    KeyValueTableName,
    delete_kv_item_v1,
    get_key_value_item,
    insert_kv_item_v1,
    load_kv_item_v1,
    put_key_value_item,
    update_kv_item_v1,
)
from keyvaluecaching import build_create_v1_sql as build_create_cache_v1_sql

import config
import constants
import metadata_converter
import text_util
from album_metadata import AlbumMetadata
from album_property_key import (
    AlbumPropertyKey,
    AlbumPropertyKeyOccurrence,
    AlbumPropertyKeyValue,
    AlbumPropertyValueOccurrence,
)
from artist_from_album import ArtistFromAlbum
from artist_metadata import ArtistMetadata
from cache_type import CacheType
from column_name import ColumnName
from disc_title import DiscTitle
from metadata_model import (
    AlbumArtistMetaModel,
    AlbumMetadataModel,
    AlbumPropertyMetaModel,
    ArtistMetadataModel,
    SongAlbumArtistMetaModel,
    SongArtistMetaModel,
    SongContributorMetaModel,
    SongMetadataModel,
)
from msgproc_provider import msgproc
from persistence_tuple import (
    AlbumPropertyValueSelection,
    ArtistAlbumCoverArt,
    CoverSource,
    DuplicateAlbumInfo,
    DuplicateAlbumOccurrence,
    PropertyByValue,
    get_cover_source_by_name,
)
from search_util import simplify
from structures import SongArtist, SongContributor
from song_metadata import SongMetadata
from table_name import DeletedTableName, TableName


class PersistenceException(Exception):
    """Raised when a Persistence error occurs."""


def __create_qmark_list(num_qmark: int) -> str:
    return ", ".join(["?"] * num_qmark)


def __adapt_flexible_timestamp(ts_bytes):
    """
    This function receives bytes from SQLite and converts them to a datetime object.
    """
    if not ts_bytes:
        return None
    # SQLite gives us bytes, so decode to string
    ts_str = ts_bytes.decode('utf-8')
    # Use the flexible logic we built earlier
    ts_str = ts_str.strip().replace('Z', '+00:00')
    try:
        # Standardize space to T for broader compatibility
        return datetime.datetime.fromisoformat(ts_str.replace(' ', 'T'))
    except ValueError:
        # Fallback for specific formats
        if '.' in ts_str:
            return datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S.%f%z")
        return datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S%z")


class SaveMode(Enum):
    UPDATED = 1
    INSERTED = 0


__artist_metadata_model_list: list[ArtistMetadataModel] = list(ArtistMetadataModel)
__artist_metadata_model_pk_list: list[ArtistMetadataModel] = list(filter(
    lambda x: x.primary_key,
    __artist_metadata_model_list))
__artist_metadata_model_non_pk_list: list[ArtistMetadataModel] = list(filter(
    lambda x: not x.primary_key,
    __artist_metadata_model_list))

__artist_metadata_model_all_column_names: list[str] = [x.column_name.value for x in __artist_metadata_model_list]
__artist_metadata_model_pk_column_names: list[str] = [x.column_name.value for x in __artist_metadata_model_pk_list]
__artist_metadata_model_non_pk_column_names: list[str] = [x.column_name.value for x in __artist_metadata_model_non_pk_list]


__album_metadata_model_list: list[AlbumMetadataModel] = list(AlbumMetadataModel)
__album_metadata_model_pk_list: list[AlbumMetadataModel] = list(filter(
    lambda x: x.primary_key,
    __album_metadata_model_list))
__album_metadata_model_non_pk_list: list[AlbumMetadataModel] = list(filter(
    lambda x: not x.primary_key,
    __album_metadata_model_list))

__album_metadata_model_all_column_names: list[str] = [x.column_name.value for x in __album_metadata_model_list]
__album_metadata_model_pk_column_names: list[str] = [x.column_name.value for x in __album_metadata_model_pk_list]
__album_metadata_model_non_pk_column_names: list[str] = [x.column_name.value for x in __album_metadata_model_non_pk_list]

__song_metadata_model_list: list[SongMetadataModel] = list(SongMetadataModel)
__song_metadata_model_pk_list: list[SongMetadataModel] = list(filter(
    lambda x: x.primary_key,
    __song_metadata_model_list))
__song_metadata_model_non_pk_list: list[SongMetadataModel] = list(filter(
    lambda x: not x.primary_key,
    __song_metadata_model_list))

__song_metadata_model_all_column_names: list[str] = [x.column_name.value for x in __song_metadata_model_list]

__song_metadata_model_pk_column_names: list[str] = [x.column_name.value for x in __song_metadata_model_pk_list]
__song_metadata_model_non_pk_column_names: list[str] = [x.column_name.value for x in __song_metadata_model_non_pk_list]


def __song_metadata_by_row(row) -> SongMetadata:
    lst: list[SongMetadataModel] = __song_metadata_model_list
    song_metadata: SongMetadata = SongMetadata()
    meta: SongMetadataModel
    for meta in SongMetadataModel:
        song_metadata.set_value(song_metadata_model=meta, value=row[lst.index(meta)])
    return song_metadata


def __artist_metadata_by_row(row) -> ArtistMetadata:
    lst: list[ArtistMetadataModel] = __artist_metadata_model_list
    artist_metadata: ArtistMetadata = ArtistMetadata()
    meta: ArtistMetadataModel
    for meta in ArtistMetadataModel:
        artist_metadata.set_value(artist_metadata_model=meta, value=row[lst.index(meta)])
    return artist_metadata


def __album_metadata_by_row(row: Any) -> AlbumMetadata:
    lst: list[AlbumMetadataModel] = __album_metadata_model_list
    album_metadata: AlbumMetadata = AlbumMetadata()
    meta: AlbumMetadataModel
    for meta in AlbumMetadataModel:
        album_metadata.set_value(album_metadata_model=meta, value=row[lst.index(meta)])
    return album_metadata


class ArtistRole(NamedTuple):
    artist_id: str
    artist_role: str


def __get_sql_create_table_album_art_by_artist_v1() -> str:
    return f"""
        CREATE TABLE {DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value}(
        {ColumnName.ARTIST_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_COVER_ART.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (
            {ColumnName.ARTIST_ID.value},
            {ColumnName.ALBUM_ID.value}),
        FOREIGN KEY ({ColumnName.ARTIST_ID.value})
            REFERENCES {TableName.ARTIST_METADATA_V1.value}({ColumnName.ARTIST_ID.value})
            ON DELETE CASCADE
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
            REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
            ON DELETE CASCADE);
    """


def __get_sql_create_table_song_metadata_v1() -> str:
    return f"""
        CREATE TABLE {TableName.SONG_METADATA_V1.value}(
        {ColumnName.SONG_ID.value} VARCHAR(255),
        {ColumnName.SONG_TITLE.value} TEXT,
        {ColumnName.SONG_ALBUM_ID.value} VARCHAR(255),
        {ColumnName.SONG_ARTIST_ID.value} VARCHAR(255),
        {ColumnName.SONG_ARTIST.value} TEXT,
        {ColumnName.SONG_COMMENT.value} TEXT,
        {ColumnName.SONG_BITDEPTH.value} INTEGER,
        {ColumnName.SONG_BITRATE.value} INTEGER,
        {ColumnName.SONG_CHANNEL_COUNT.value} INTEGER,
        {ColumnName.SONG_SAMPLING_RATE.value} INTEGER,
        {ColumnName.SONG_SIZE.value} INTEGER,
        {ColumnName.SONG_SUFFIX.value} VARCHAR(32),
        {ColumnName.SONG_DISC_NUMBER.value} INTEGER,
        {ColumnName.SONG_TRACK.value} INTEGER,
        {ColumnName.SONG_TYPE.value} VARCHAR(32),
        {ColumnName.SONG_DURATION.value} INTEGER,
        {ColumnName.SONG_CONTENT_TYPE.value} VARCHAR(32),
        {ColumnName.SONG_COVER_ART.value} TEXT,
        {ColumnName.SONG_CREATED.value} TIMESTAMP,
        {ColumnName.SONG_DISPLAY_ALBUM_ARTIST.value} TEXT,
        {ColumnName.SONG_DISPLAY_ARTIST.value} TEXT,
        {ColumnName.SONG_EXPLICIT_STATUS.value} VARCHAR(64),
        {ColumnName.SONG_GENRE.value} TEXT,
        {ColumnName.SONG_IS_DIR.value} INTEGER,
        {ColumnName.SONG_MEDIA_TYPE.value} VARCHAR(64),
        {ColumnName.SONG_MUSICBRAINZ_ID.value} VARCHAR(64),
        {ColumnName.SONG_PATH.value} TEXT,
        {ColumnName.SONG_PLAY_COUNT.value} INTEGER,
        {ColumnName.SONG_PLAYED.value} TIMESTAMP,
        {ColumnName.SONG_YEAR.value} INTEGER,
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        {ColumnName.UPDATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY ({ColumnName.SONG_ID.value}),
        FOREIGN KEY ({ColumnName.SONG_ALBUM_ID.value})
            REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
"""


__sql_create_table_album_metadata_v1: str = f"""
        CREATE TABLE {TableName.ALBUM_METADATA_V1.value}(
        {ColumnName.ALBUM_ID.value} VARCHAR(255) PRIMARY KEY,
        {ColumnName.QUALITY_BADGE.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP,
        {ColumnName.UPDATED_TIMESTAMP.value} TIMESTAMP)
"""


__sql_create_table_artist_metadata_v1: str = f"""
        CREATE TABLE {TableName.ARTIST_METADATA_V1.value}(
        {ColumnName.ARTIST_ID.value} VARCHAR(255) PRIMARY KEY,
        {ColumnName.ARTIST_NAME.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP,
        {ColumnName.UPDATED_TIMESTAMP.value} TIMESTAMP)
"""


__sql_create_table_artist_role_v1: str = f"""
        CREATE TABLE {TableName.ARTIST_ROLE_V1.value}(
        {ColumnName.ARTIST_ID.value} VARCHAR(255),
        {ColumnName.ARTIST_ROLE.value} VARCHAR(255),
        PRIMARY KEY ({ColumnName.ARTIST_ID.value}, {ColumnName.ARTIST_ROLE.value}),
        FOREIGN KEY ({ColumnName.ARTIST_ID.value})
        REFERENCES {TableName.ARTIST_METADATA_V1.value}({ColumnName.ARTIST_ID.value})
        ON DELETE CASCADE);
"""


__sql_create_table_album_artist_v1: str = f"""
        CREATE TABLE {TableName.ALBUM_ARTIST_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ARTIST_ID.value} VARCHAR(255),
        {ColumnName.ARTIST_NAME.value} VARCHAR(255),
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
"""


__sql_create_table_album_disc_v1: str = f"""
        CREATE TABLE {TableName.ALBUM_DISC_V1.value}(
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.DISC_NUM.value} INTEGER,
        {ColumnName.DISC_TITLE.value} VARCHAR(255),
        PRIMARY KEY ({ColumnName.ALBUM_ID.value}, {ColumnName.DISC_NUM.value})
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
"""


def __get_sql_create_table_album_genre_v1() -> str:
    return f"""
        CREATE TABLE {TableName.ALBUM_GENRE_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_GENRE.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_album_record_label_v1() -> str:
    return f"""
        CREATE TABLE {TableName.ALBUM_RECORD_LABEL_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_RECORD_LABEL.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_album_mood_v1() -> str:
    return f"""
        CREATE TABLE {TableName.ALBUM_MOOD_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_MOOD.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_song_album_artist_v1() -> str:
    return f"""
        CREATE TABLE {TableName.SONG_ALBUM_ARTIST_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {SongAlbumArtistMetaModel.SONG_ID.column_name.value} VARCHAR(255),
        {SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_song_album_artist UNIQUE(
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value}),
        FOREIGN KEY ({ColumnName.SONG_ID.value})
        REFERENCES {TableName.SONG_METADATA_V1.value}({SongMetadataModel.SONG_ID.column_name.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_song_contributor_v1() -> str:
    return f"""
        CREATE TABLE {TableName.SONG_CONTRIBUTOR_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {SongContributorMetaModel.SONG_ID.column_name.value} VARCHAR(255),
        {SongContributorMetaModel.SONG_ARTIST_ID.column_name.value} VARCHAR(255),
        {SongContributorMetaModel.SONG_CONTRIBUTOR_ROLE.column_name.value} VARCHAR(255),
        {SongContributorMetaModel.SONG_CONTRIBUTOR_SUB_ROLE.column_name.value} VARCHAR(255),
        {SongContributorMetaModel.SONG_ALBUM_ID.column_name.value} VARCHAR(255),
        {SongContributorMetaModel.CREATED_TIMESTAMP.column_name.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_song_artist UNIQUE(
            {SongContributorMetaModel.SONG_ID.column_name.value},
            {SongContributorMetaModel.SONG_ARTIST_ID.column_name.value}),
        FOREIGN KEY ({ColumnName.SONG_ID.value})
        REFERENCES {TableName.SONG_METADATA_V1.value}({SongMetadataModel.SONG_ID.column_name.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_album_property_v1() -> str:
    return f"""
        CREATE TABLE {TableName.ALBUM_PROPERTY_V1.value}(
        {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} VARCHAR(255),
        {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} VARCHAR(255),
        {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} VARCHAR(255),
        {AlbumPropertyMetaModel.CREATED_TIMESTAMP.column_name.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        {AlbumPropertyMetaModel.UPDATED_TIMESTAMP.column_name.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (
            {AlbumPropertyMetaModel.ALBUM_ID.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value})
        FOREIGN KEY ({AlbumPropertyMetaModel.ALBUM_ID.column_name.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({AlbumPropertyMetaModel.ALBUM_ID.column_name.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_song_artist_v1() -> str:
    return f"""
        CREATE TABLE {TableName.SONG_ARTIST_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {SongArtistMetaModel.SONG_ID.column_name.value} VARCHAR(255),
        {SongArtistMetaModel.SONG_ARTIST_ID.column_name.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_song_artist UNIQUE(
            {SongArtistMetaModel.SONG_ID.column_name.value},
            {SongArtistMetaModel.SONG_ARTIST_ID.column_name.value}),
        FOREIGN KEY ({ColumnName.SONG_ID.value})
        REFERENCES {TableName.SONG_METADATA_V1.value}({SongMetadataModel.SONG_ID.column_name.value})
        ON DELETE CASCADE);
    """


def __get_sql_create_table_album_release_type_v1() -> str:
    return f"""
        CREATE TABLE {TableName.ALBUM_RELEASE_TYPE_V1.value}(
        {ColumnName.ID.value} INTEGER PRIMARY KEY AUTOINCREMENT,
        {ColumnName.ALBUM_ID.value} VARCHAR(255),
        {ColumnName.ALBUM_RELEASE_TYPE.value} VARCHAR(255),
        {ColumnName.CREATED_TIMESTAMP.value} TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY ({ColumnName.ALBUM_ID.value})
        REFERENCES {TableName.ALBUM_METADATA_V1.value}({ColumnName.ALBUM_ID.value})
        ON DELETE CASCADE);
    """


def __get_sql_alter_table_add_column(table_name: TableName, column_name: ColumnName, column_type: str) -> str:
    return f"""
        ALTER TABLE {table_name.value}
        ADD COLUMN {column_name.value} {column_type}
    """


def create_index_on_columns(table_name: str, index_name: str, column_name_list: list[ColumnName]) -> str:
    return (f"CREATE INDEX idx_{table_name}_{index_name} "
            f"ON {table_name}({', '.join([x.value for x in column_name_list])})")


def create_index_on_single_column(table_name: str, column_name: str) -> str:
    return f"CREATE INDEX idx_{table_name}_{column_name} ON {table_name}({column_name})"


def __get_sql_oldest_metadata(table_name: str) -> str:
    return f"""
        SELECT {ColumnName.UPDATED_TIMESTAMP.value}
        FROM {table_name}
        ORDER BY {ColumnName.UPDATED_TIMESTAMP.value} ASC
        LIMIT 1
    """


def __get_sqlite3_selector(connection: sqlite3.Connection | None = None) -> sqlhelper.SqlSelector:
    return sqlite3util.get_sqlite3_selector(connection if connection is not None else __get_connection())


def __get_sqlite3_executor(connection: sqlite3.Connection | None = None) -> sqlhelper.SqlExecutor:
    return sqlite3util.get_sqlite3_executor(connection if connection is not None else __get_connection())


def get_random_cover_art_by_artist_id(artist_id: str, connection: sqlite3.Connection | None = None) -> list[ArtistAlbumCoverArt]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    art_list: list[ArtistAlbumCoverArt] = []
    sql: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_COVER_ART.value}
        FROM
            {TableName.ALBUM_METADATA_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN (
                SELECT
                    DISTINCT {ColumnName.ALBUM_ID.value}
                FROM (
                    SELECT {ColumnName.ALBUM_ID.value}
                        FROM {TableName.ALBUM_ARTIST_V1.value}
                        WHERE {ColumnName.ARTIST_ID.value} = ?
                    UNION ALL
                    SELECT {ColumnName.ALBUM_ID.value}
                        FROM {TableName.ALBUM_METADATA_V1.value}
                        WHERE {ColumnName.ALBUM_ARTIST_ID.value} = ?))
    """
    # msgproc.log(sql)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=(artist_id, artist_id))
    # Any?
    for row in rows if rows else []:
        album_id: str = row[0]
        cover_art: str = row[1]
        msgproc.log(f"get_random_cover_art_by_artist_id -> adding artist_id [{artist_id}] "
                    f"album_id [{album_id}] "
                    f"cover_art [{cover_art}]")
        art_list.append(ArtistAlbumCoverArt(
            artist_id=artist_id,
            cover_source=CoverSource.ALBUM,
            object_id=album_id,
            cover_art=cover_art))
    if connection is None:
        the_connection.close()
    return art_list


class ArtistEntry(NamedTuple):
    artist_id: str
    artist_name: str
    artist_sort_name: str
    artist_cover_art: str


class ArtistRoleEntry(NamedTuple):
    artist_role: str
    random_artist_id: str
    random_artist_name: str
    random_artist_cover_art: str | None


class ArtistRoleInitialEntry(NamedTuple):
    artist_role: str
    artist_initial: str
    random_artist_id: str
    random_artist_sort_name: str
    random_artist_cover_art: str | None


class SongAlbumArtistEntry(NamedTuple):
    song_album_artist_id: str
    song_album_id: str


class SongArtistEntry(NamedTuple):
    song_artist_id: str
    song_album_id: str


class SongContributorEntry(NamedTuple):
    song_artist_id: str
    song_contributor_role: str
    song_contributor_sub_role: str | None
    song_album_id: str


def get_artist_roles(connection: sqlite3.Connection | None = None) -> list[ArtistRoleEntry]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    sql: str = f"""
        SELECT
            {ColumnName.ARTIST_ROLE.value},
            {ColumnName.ARTIST_ID.value},
            {ColumnName.ARTIST_NAME.value},
            {ColumnName.ARTIST_COVER_ART.value}
        FROM (
            SELECT
                arv.{ColumnName.ARTIST_ROLE.value},
                amv.{ColumnName.ARTIST_ID.value},
                amv.{ColumnName.ARTIST_NAME.value},
                amv.{ColumnName.ARTIST_COVER_ART.value},
                ROW_NUMBER() OVER (
                    PARTITION BY arv.{ColumnName.ARTIST_ROLE.value}
                    ORDER BY
                        -- 1. Prioritize rows where art is NOT NULL and NOT empty
                        (amv.{ColumnName.ARTIST_COVER_ART.value} IS NULL OR amv.{ColumnName.ARTIST_COVER_ART.value} = '') ASC,
                        -- 2. Randomize within those two groups
                        RANDOM()
                    ) as rank
            FROM
                {TableName.ARTIST_ROLE_V1.value} arv
            JOIN
                {TableName.ARTIST_METADATA_V1.value} amv
                ON arv.{ColumnName.ARTIST_ID.value} = amv.{ColumnName.ARTIST_ID.value})
        WHERE rank = 1
        ORDER BY {ColumnName.ARTIST_ROLE.value};
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=())
    # Any?
    res: list[ArtistRoleEntry] = []
    for row in rows if rows else []:
        role_name: str = row[0]
        artist_id: str = row[1]
        artist_name: str = row[2]
        artist_cover_art: str = row[3]
        entry: ArtistRoleEntry = ArtistRoleEntry(
            artist_role=role_name,
            random_artist_id=artist_id,
            random_artist_name=artist_name,
            random_artist_cover_art=artist_cover_art)
        res.append(entry)
    if connection is None:
        the_connection.close()
    return res


def get_artist_role_initials(artist_role: str, connection: sqlite3.Connection | None = None) -> list[ArtistRoleInitialEntry]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    sql: str = f"""
        SELECT
            initial,
            {ArtistMetadataModel.ARTIST_ID.column_name.value},
            {ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value},
            {ArtistMetadataModel.ARTIST_COVER_ART.column_name.value}
        FROM (
            SELECT
                UPPER(SUBSTR(amv.{ColumnName.ARTIST_SORT_NAME.value}, 1, 1)) AS initial,
                amv.{ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value},
                amv.{ArtistMetadataModel.ARTIST_COVER_ART.column_name.value},
                amv.{ArtistMetadataModel.ARTIST_ID.column_name.value},
                ROW_NUMBER() OVER (
                    PARTITION BY UPPER(SUBSTR(amv.artist_sort_name, 1, 1))
                    ORDER BY
                        -- 1. Prioritize rows with art
                        (amv.{ArtistMetadataModel.ARTIST_COVER_ART.column_name.value} IS NULL
                            OR amv.{ArtistMetadataModel.ARTIST_COVER_ART.column_name.value} = '') ASC,
                        -- 2. Randomize within the group
                        RANDOM()
                ) as rank
            FROM {TableName.ARTIST_METADATA_V1.value} amv
            JOIN {TableName.ARTIST_ROLE_V1.value} arv
                ON amv.{ArtistMetadataModel.ARTIST_ID.column_name.value} = arv.{ColumnName.ARTIST_ID.value}
            WHERE arv.{ColumnName.ARTIST_ROLE.value} = ?  -- Parameterized Role
        )
        WHERE rank = 1
        ORDER BY initial;
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=(artist_role,))
    # Any?
    res: list[ArtistRoleInitialEntry] = []
    for row in rows if rows else []:
        artist_initial: str = row[0]
        artist_id: str = row[1]
        artist_sort_name: str = row[2]
        artist_cover_art: str = row[3]
        entry: ArtistRoleInitialEntry = ArtistRoleInitialEntry(
            artist_role=artist_role,
            artist_initial=artist_initial,
            random_artist_id=artist_id,
            random_artist_sort_name=artist_sort_name,
            random_artist_cover_art=artist_cover_art)
        res.append(entry)
    if connection is None:
        the_connection.close()
    return res


def get_artist_by_role_and_initial(
        artist_role: str,
        initial: str,
        offset: int,
        limit: int,
        connection: sqlite3.Connection | None = None) -> list[ArtistEntry]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    sql: str = f"""
        SELECT
            amv.artist_id,
            amv.artist_name,
            amv.artist_sort_name,
            amv.artist_cover_art
        FROM {TableName.ARTIST_METADATA_V1.value} amv
        JOIN artist_role_v1 arv ON amv.artist_id = arv.artist_id
        WHERE arv.artist_role = ?
        AND UPPER(amv.artist_sort_name) LIKE ?
        ORDER BY UPPER(amv.artist_sort_name)
        LIMIT ? OFFSET ?;
    """
    t = (artist_role, f"{initial}%", limit, offset)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=t)
    # Any?
    res: list[ArtistEntry] = []
    for row in rows if rows else []:
        artist_id: str = row[0]
        artist_name: str = row[1]
        artist_sort_name: str = row[2]
        artist_cover_art: str = row[3]
        entry: ArtistEntry = ArtistEntry(
            artist_id=artist_id,
            artist_name=artist_name,
            artist_sort_name=artist_sort_name,
            artist_cover_art=artist_cover_art)
        res.append(entry)
    if connection is None:
        the_connection.close()
    return res


def get_artist_id_list_by_display_name(
        artist_display_name: str,
        connection: sqlite3.Connection | None = None) -> list[str]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    res: list[str] = []
    sql: str = f"""
        SELECT DISTINCT({ColumnName.ARTIST_ID.value})
        FROM (
            SELECT DISTINCT({ColumnName.ARTIST_ID.value}) AS {ColumnName.ARTIST_ID.value}
                FROM {TableName.ALBUM_ARTIST_V1.value}
                WHERE {ColumnName.ALBUM_ID.value} in (
                    SELECT {ColumnName.ALBUM_ID.value}
                        FROM {TableName.ALBUM_METADATA_V1.value}
                        WHERE {ColumnName.ALBUM_DISPLAY_ARTIST.value} = ?)
            UNION ALL
            SELECT DISTINCT({ColumnName.ARTIST_ID.value}) as {ColumnName.ARTIST_ID.value}
                FROM {TableName.ARTIST_METADATA_V1.value}
                WHERE
                    {ColumnName.ARTIST_SORT_NAME.value} = ?
                    or {ColumnName.ARTIST_NAME.value} = ?)
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=(
            artist_display_name,
            artist_display_name,
            artist_display_name))
    # Any?
    for row in rows if rows else []:
        artist_id: str = row[0]
        if artist_id is not None and len(artist_id) > 0 and artist_id not in res:
            res.append(artist_id)
    if connection is None:
        the_connection.close()
    return res


def get_random_albums_with_cover_art(
        album_count: int,
        connection: sqlite3.Connection | None = None) -> list[AlbumMetadata]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    column_list_names: list[str] = __album_metadata_model_all_column_names
    column_list_names_joined = ", ".join(column_list_names)
    sql_direct: str = f"""
        SELECT {column_list_names_joined}
            FROM {TableName.ALBUM_METADATA_V1.value}
            WHERE {AlbumMetadataModel.ALBUM_COVER_ART.column_name.value} IS NOT NULL
            ORDER BY RANDOM()
            LIMIT ?
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql_direct,
        parameters=((album_count,)))
    res: list[AlbumMetadata] = []
    for row in rows if rows else []:
        album_metadata: AlbumMetadata = __album_metadata_by_row(row=row)
        res.append(album_metadata)
    if connection is None:
        the_connection.close()
    return res


def get_random_album_by_genre(
        genre_name: str,
        connection: sqlite3.Connection | None = None) -> AlbumMetadata | None:
    verbose: bool = config.get_verbose_logging()
    the_connection: sqlite3.Connection = get_working_connection(connection)
    album_metadata: AlbumMetadata | None = None
    column_list_names: list[str] = __album_metadata_model_all_column_names
    column_list_names_joined = ", ".join(column_list_names)
    sql_direct: str = f"""
        SELECT {column_list_names_joined}
            FROM {TableName.ALBUM_METADATA_V1.value}
            WHERE {ColumnName.ALBUM_GENRE.value} = ?
            ORDER BY RANDOM()
            LIMIT 1
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql_direct,
        parameters=((genre_name,)))
    if verbose:
        msgproc.log(f"get_random_album_by_genre query #1 for [{genre_name}] "
                    f"row_count [{len(rows) if rows else 0}]")
    if rows is not None and len(rows) > 0:
        if len(rows) > 1:
            raise PersistenceException(f"get_random_album_by_genre query #1 for [{genre_name}] should select a single record")
        album_metadata = __album_metadata_by_row(row=rows[0])
    else:
        if verbose:
            msgproc.log(f"get_random_album_by_genre query #1 for [{genre_name}] "
                        f"row_count [{len(rows) if rows else 0}], no data available")
    # try using secondary table if needed
    if album_metadata is None:
        sql_sec: str = f"""
            SELECT {column_list_names_joined}
            FROM {TableName.ALBUM_METADATA_V1.value}
            WHERE {ColumnName.ALBUM_ID.value} = (
                SELECT {ColumnName.ALBUM_ID.value}
                FROM {TableName.ALBUM_GENRE_V1.value}
                WHERE {ColumnName.ALBUM_GENRE.value} = ?
                ORDER BY RANDOM()
                LIMIT 1)
        """
        rows = __get_sqlite3_selector(connection=the_connection)(
            sql=sql_sec,
            parameters=((genre_name,)))
        if verbose:
            msgproc.log(f"get_random_album_by_genre query #2 for [{genre_name}] "
                        f"row_count [{len(rows) if rows else 0}]")
        if rows is not None and len(rows) > 0:
            if len(rows) > 1:
                raise PersistenceException(f"get_random_album_by_genre query #2 for [{genre_name}] should select a single record")
            row: Any = rows[0]
            album_metadata = __album_metadata_by_row(row=row)
        else:
            if verbose:
                msgproc.log(f"get_random_album_by_genre query #2 for [{genre_name}] "
                            f"row_count [{len(rows) if rows else 0}], no data available")
    if connection is None:
        the_connection.close()
    if verbose:
        msgproc.log(f"get_random_album_by_genre for [{genre_name}] -> "
                    f"album_id [{album_metadata.album_id if album_metadata else ''}] "
                    f"cover_art [{album_metadata.album_cover_art if album_metadata else ''}]")
    return album_metadata


def choose_artist_album_cover_art(lst: list[ArtistAlbumCoverArt]) -> ArtistAlbumCoverArt | None:
    if not lst or len(lst) == 0:
        # safeguard
        return None
    # the ones that come from the artist metadata are preferable
    best_cover_art_list: list[ArtistAlbumCoverArt] = list(filter(lambda x: x.cover_source == CoverSource.ARTIST, lst))
    if len(best_cover_art_list) > 0:
        # best choice is presumably the first
        return best_cover_art_list[0]
    # as a second choice, we look for source to be an album
    best_cover_art_list = list(filter(lambda x: x.cover_source == CoverSource.ALBUM, lst))
    if len(best_cover_art_list) > 0:
        # best choice is presumably the first
        return best_cover_art_list[0]
    # otherwise, just choose randomly
    return secrets.choice(lst)


def get_cover_art_list_by_artist_id(
        artist_id: str,
        connection: sqlite3.Connection | None = None) -> list[ArtistAlbumCoverArt]:
    d: dict[str, list[ArtistAlbumCoverArt]] = get_cover_art_list_by_artist_id_list(
        artist_id_list=[artist_id],
        connection=connection)
    return d.get(artist_id, [])


def get_cover_art_list_by_artist_id_list(
        artist_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[ArtistAlbumCoverArt]]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    res: dict[str, list[ArtistAlbumCoverArt]] = {}
    qmark_list: str = __create_qmark_list(len(artist_id_list))
    sql: str = f"""
        SELECT
            {ArtistMetadataModel.ARTIST_ID.column_name.value} AS {ColumnName.ARTIST_ID.value},
            'artist' as object_type,
            {ArtistMetadataModel.ARTIST_ID.column_name.value} AS object_id,
            {ArtistMetadataModel.ARTIST_COVER_ART.column_name.value} AS {ColumnName.ALBUM_COVER_ART.value}
        FROM
            {TableName.ARTIST_METADATA_V1.value}
        WHERE
            {ColumnName.ARTIST_ID.value} IN ({qmark_list})
            AND {ArtistMetadataModel.ARTIST_COVER_ART.column_name.value} IS NOT NULL
        UNION ALL
        SELECT
            {AlbumMetadataModel.ALBUM_ARTIST_ID.column_name.value} AS {ColumnName.ARTIST_ID.value},
            'album' as object_type,
            {AlbumMetadataModel.ALBUM_ID.column_name.value} AS object_id,
            {AlbumMetadataModel.ALBUM_COVER_ART.column_name.value} AS {ColumnName.ALBUM_COVER_ART.value}
        FROM
            {TableName.ALBUM_METADATA_V1.value}
        WHERE
            {ColumnName.ARTIST_ID.value} IN ({qmark_list})
            AND {ColumnName.ALBUM_COVER_ART.value} IS NOT NULL
        UNION ALL
        SELECT
            {ColumnName.SONG_ARTIST_ID.value} AS {ColumnName.ARTIST_ID.value},
            'album' as object_type,
            {ColumnName.SONG_ALBUM_ID.value} AS object_id,
            {ColumnName.SONG_COVER_ART.value} AS {ColumnName.ALBUM_COVER_ART.value}
        FROM
            {TableName.SONG_METADATA_V1.value}
        WHERE
            {ColumnName.SONG_ARTIST_ID.value} IN ({qmark_list})
            AND {ColumnName.SONG_COVER_ART.value} IS NOT NULL
        UNION ALL
        SELECT
            aav.{ColumnName.ARTIST_ID.value} AS {ColumnName.ARTIST_ID.value},
            'album' as object_type,
            amv.{AlbumMetadataModel.ALBUM_ID.column_name.value} AS object_id,
            amv.{AlbumMetadataModel.ALBUM_COVER_ART.column_name.value} AS {ColumnName.ALBUM_COVER_ART.value}
        FROM
            {TableName.ALBUM_METADATA_V1.value} amv,
            {TableName.ALBUM_ARTIST_V1.value} aav
        WHERE
            amv.{AlbumMetadataModel.ALBUM_ID.column_name.value} = aav.{AlbumMetadataModel.ALBUM_ID.column_name.value}
            AND aav.{ColumnName.ARTIST_ID.value} IN ({qmark_list})
            AND amv.{AlbumMetadataModel.ALBUM_COVER_ART.column_name.value} IS NOT NULL
        UNION ALL
        SELECT
            sav2.{SongArtistMetaModel.SONG_ARTIST_ID.column_name.value},
            'song' as object_type,
            sav2.{SongArtistMetaModel.SONG_ALBUM_ID.column_name.value} as object_id,
            sm2.{SongMetadataModel.SONG_COVER_ART.column_name.value}
        FROM
            {TableName.SONG_ARTIST_V1.value} sav2
            JOIN {TableName.SONG_METADATA_V1.value} sm2
                on sav2.{SongArtistMetaModel.SONG_ID.column_name.value} = sm2.{SongMetadataModel.SONG_ID.column_name.value}
        WHERE
            sav2.{SongArtistMetaModel.SONG_ARTIST_ID.column_name.value} IN ({qmark_list})
            AND sm2.{SongMetadataModel.SONG_COVER_ART.column_name.value} IS NOT NULL
        UNION ALL
        SELECT
            sav1.{SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value},
            'song' as object_type,
            sav1.{SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value} as object_id,
            sm1.{SongMetadataModel.SONG_COVER_ART.column_name.value}
        FROM
            {TableName.SONG_ALBUM_ARTIST_V1.value} sav1
            JOIN {TableName.SONG_METADATA_V1.value} sm1
                on sav1.{SongAlbumArtistMetaModel.SONG_ID.column_name.value} = sm1.{SongMetadataModel.SONG_ID.column_name.value}
        WHERE
            sav1.{SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value} IN ({qmark_list})
            AND sm1.{SongMetadataModel.SONG_COVER_ART.column_name.value} IS NOT NULL
        UNION ALL
        SELECT
            sav3.{SongContributorMetaModel.SONG_ARTIST_ID.column_name.value},
            'song' as object_type,
            sav3.{SongContributorMetaModel.SONG_ALBUM_ID.column_name.value} as object_id,
            sm3.{SongMetadataModel.SONG_COVER_ART.column_name.value}
        FROM
            {TableName.SONG_CONTRIBUTOR_V1.value} sav3
            JOIN {TableName.SONG_METADATA_V1.value} sm3
                on sav3.{SongArtistMetaModel.SONG_ID.column_name.value} = sm3.{SongContributorMetaModel.SONG_ID.column_name.value}
        WHERE
            sav3.{SongContributorMetaModel.SONG_ARTIST_ID.column_name.value} IN ({qmark_list})
            AND sm3.{SongMetadataModel.SONG_COVER_ART.column_name.value} IS NOT NULL
    """
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=tuple(artist_id_list * 7))
    # Any?
    occ_set: set[tuple[str, str]] = set()
    for row in rows if rows else []:
        artist_id: str = row[0]
        object_id: str = row[2]
        cover_art: str = row[3]
        # avoid duplicate tuple (artist_id, album_id)
        if (artist_id, object_id) in occ_set:
            continue
        occ_set.add((artist_id, object_id))
        entry: ArtistAlbumCoverArt = ArtistAlbumCoverArt(
            artist_id=artist_id,
            cover_source=get_cover_source_by_name(row[1]),
            object_id=object_id,
            cover_art=cover_art)
        entry_list: list[ArtistAlbumCoverArt] | None = res.get(entry.artist_id, None)
        if not entry_list:
            entry_list = []
            res[entry.artist_id] = entry_list
        entry_list.append(entry)
    if connection is None:
        the_connection.close()
    return res


def get_genre_list_by_artist_id(
        artist_id: str,
        connection: sqlite3.Connection | None = None) -> list[str]:
    return get_genre_list_by_artist_id_dict(
        artist_id_list=[artist_id],
        connection=connection).get(artist_id, [])


def get_genre_list_by_artist_id_dict(
        artist_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    res: dict[str, list[str]] = {x: [] for x in artist_id_list} if artist_id_list else {}
    if not res:
        return res
    the_connection: sqlite3.Connection = get_working_connection(connection)
    # Each artist id is repeated in five union branches: keep the number of bound
    # parameters well below the sqlite limit by working on chunks.
    chunk_size: int = 100
    start: int
    for start in range(0, len(artist_id_list), chunk_size):
        __load_genre_list_by_artist_id_chunk(
            artist_id_list=artist_id_list[start:start + chunk_size],
            res=res,
            connection=the_connection)
    if connection is None:
        the_connection.close()
    return res


def __load_genre_list_by_artist_id_chunk(
        artist_id_list: list[str],
        res: dict[str, list[str]],
        connection: sqlite3.Connection):
    qmark_list: str = __create_qmark_list(len(artist_id_list))
    # albums related to the artist directly (album artist) or through its songs
    # (song artist, song album artist, song contributor)
    sql_album_id_list: str = f"""
        SELECT {ColumnName.ARTIST_ID.value} AS artist_id, {ColumnName.ALBUM_ID.value} AS album_id
            FROM {TableName.ALBUM_ARTIST_V1.value}
            WHERE {ColumnName.ARTIST_ID.value} IN ({qmark_list})
        UNION ALL
        SELECT {ColumnName.ALBUM_ARTIST_ID.value} AS artist_id, {ColumnName.ALBUM_ID.value} AS album_id
            FROM {TableName.ALBUM_METADATA_V1.value}
            WHERE {ColumnName.ALBUM_ARTIST_ID.value} IN ({qmark_list})
        UNION ALL
        SELECT sav.{SongArtistMetaModel.SONG_ARTIST_ID.column_name.value} AS artist_id,
               sm.{SongMetadataModel.SONG_ALBUM_ID.column_name.value} AS album_id
            FROM {TableName.SONG_ARTIST_V1.value} sav
            JOIN {TableName.SONG_METADATA_V1.value} sm
                ON sav.{SongArtistMetaModel.SONG_ID.column_name.value} = sm.{SongMetadataModel.SONG_ID.column_name.value}
            WHERE sav.{SongArtistMetaModel.SONG_ARTIST_ID.column_name.value} IN ({qmark_list})
        UNION ALL
        SELECT sav.{SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value} AS artist_id,
               sm.{SongMetadataModel.SONG_ALBUM_ID.column_name.value} AS album_id
            FROM {TableName.SONG_ALBUM_ARTIST_V1.value} sav
            JOIN {TableName.SONG_METADATA_V1.value} sm
                ON sav.{SongAlbumArtistMetaModel.SONG_ID.column_name.value} = sm.{SongMetadataModel.SONG_ID.column_name.value}
            WHERE sav.{SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value} IN ({qmark_list})
        UNION ALL
        SELECT sav.{SongContributorMetaModel.SONG_ARTIST_ID.column_name.value} AS artist_id,
               sm.{SongMetadataModel.SONG_ALBUM_ID.column_name.value} AS album_id
            FROM {TableName.SONG_CONTRIBUTOR_V1.value} sav
            JOIN {TableName.SONG_METADATA_V1.value} sm
                ON sav.{SongContributorMetaModel.SONG_ID.column_name.value} = sm.{SongMetadataModel.SONG_ID.column_name.value}
            WHERE sav.{SongContributorMetaModel.SONG_ARTIST_ID.column_name.value} IN ({qmark_list})
    """
    sql_parameters: tuple[str, ...] = tuple(artist_id_list * 5)
    # use album metadata
    sql_meta: str = f"""
        SELECT DISTINCT aa.artist_id, am.{ColumnName.ALBUM_GENRE_LIST.value}
            FROM ({sql_album_id_list}) aa
            JOIN {TableName.ALBUM_METADATA_V1.value} am
                ON aa.album_id = am.{ColumnName.ALBUM_ID.value}
    """
    rows: list[Any] = __get_sqlite3_selector(connection=connection)(sql=sql_meta, parameters=sql_parameters)
    for row in rows if rows else []:
        genre_list: list[str] = res.setdefault(row[0], [])
        g_list: list[str] = text_util.text_to_str_list(raw_value=row[1])
        for genre in g_list:
            if genre is not None and len(genre) > 0 and genre not in genre_list:
                genre_list.append(genre)
    sql_genre: str = f"""
        SELECT DISTINCT aa.artist_id, ag.{ColumnName.ALBUM_GENRE.value}
            FROM ({sql_album_id_list}) aa
            JOIN {TableName.ALBUM_GENRE_V1.value} ag
                ON aa.album_id = ag.{ColumnName.ALBUM_ID.value}
    """
    rows = __get_sqlite3_selector(connection=connection)(sql=sql_genre, parameters=sql_parameters)
    for row in rows if rows else []:
        genre_list = res.setdefault(row[0], [])
        genre: str = row[1]
        if genre is not None and len(genre) > 0 and genre not in genre_list:
            genre_list.append(genre)


def get_oldest_metadata(
        table_name: TableName,
        connection: sqlite3.Connection | None = None) -> datetime.datetime | None:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=__get_sql_oldest_metadata(table_name=table_name.value),
        parameters=())
    if connection is None:
        the_connection.close()
    if not rows:
        return None
    if len(rows) > 1:
        raise PersistenceException(f"get_oldest_metadata on {table_name.value} should retrieve only one record")
    # just return first column of first row
    oldest: datetime.datetime = rows[0][0]
    return oldest.replace(tzinfo=datetime_util.get_default_timezone()) if oldest is not None and oldest.tzinfo is None else oldest


def _get_song_metadata_by_song_id(song_id: str, connection: sqlite3.Connection | None = None) -> SongMetadata | None:
    start: float = time.time()
    result: SongMetadata | None = __load_song_metadata(song_id=song_id, connection=connection)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"_get_song_metadata_by_song_id for song_id [{song_id}] "
                    f"executed in [{elapsed:.3f}] "
                    f"found [{result is not None}]")
    return result


def get_song_metadata_dict(song_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, SongMetadata]:
    start: float = time.time()
    result: dict[str, SongMetadata] = __load_song_metadata_dict(song_id_list=song_id_list, connection=connection)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"get_song_metadata_dict for song_id list size [{len(song_id_list)}] "
                    f"executed in [{elapsed:.3f}] "
                    f"found [{result is not None}]")
    return result


def get_album_metadata_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, AlbumMetadata]:
    start: float = time.time()
    result: dict[str, AlbumMetadata] = __load_album_metadata_dict(album_id_list=album_id_list, connection=connection)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"get_album_metadata_dict for album_id list size [{len(album_id_list)}] "
                    f"executed in [{elapsed:.3f}] "
                    f"found [{result is not None}]")
    return result


def get_album_properties_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, dict[str, list[Any]]]:
    return __load_album_properties_dict(album_id_list=album_id_list, connection=connection)


def get_album_artists_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[ArtistFromAlbum]]:
    return __load_album_artists_dict(album_id_list=album_id_list, connection=connection)


def get_song_album_artists_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongAlbumArtistEntry]]:
    return __load_song_album_artists_dict(song_id_list=song_id_list, connection=connection)


def song_album_artists_equals(
        first: list[SongArtist] | None,
        second: list[SongAlbumArtistEntry] | None) -> bool:
    if first is second:
        return True
    if first is None or second is None:
        return False
    first_set: set[str] = {x.artist_id for x in first}
    second_set: set[str] = {x.song_album_artist_id for x in second}
    return first_set == second_set


def get_song_artists_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongArtistEntry]]:
    return __load_song_artists_dict(song_id_list=song_id_list, connection=connection)


def song_artists_equals(
        first: list[SongArtist] | None,
        second: list[SongArtistEntry] | None) -> bool:
    if first is second:
        return True
    if first is None or second is None:
        return False
    first_set: set[str] = {x.artist_id for x in first}
    second_set: set[str] = {x.song_artist_id for x in second}
    return first_set == second_set


def get_song_contributors_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongContributorEntry]]:
    return __load_song_contributors_dict(song_id_list=song_id_list, connection=connection)


def song_contributors_equals(
        first: list[SongContributor] | None,
        second: list[SongContributorEntry] | None) -> bool:
    if first is second:
        return True
    if first is None or second is None:
        return False
    first_set: set[tuple[str, str, str | None]] = {
        (x.artist_id, x.role, x.sub_role) for x in first
    }
    second_set: set[tuple[str, str, str | None]] = {
        (x.song_artist_id, x.song_contributor_role, x.song_contributor_sub_role) for x in second
    }
    return first_set == second_set


def get_album_genres_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    return __load_album_genres_dict(album_id_list=album_id_list, connection=connection)


def get_album_discs_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[DiscTitle]]:
    return __load_album_discs_dict(album_id_list=album_id_list, connection=connection)


def get_album_moods_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    return __load_album_moods_dict(album_id_list=album_id_list, connection=connection)


def get_album_release_types_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    return __load_album_release_types_dict(album_id_list=album_id_list, connection=connection)


def get_album_record_labels_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    return __load_album_record_labels_dict(album_id_list=album_id_list, connection=connection)


def album_properties_contained(
        album_id: str,
        album_properties: dict[str, list[Any]],
        album_properties_dict: dict[str, dict[str, list[Any]]]) -> bool:
    existing_properties: dict[str, list[Any]] = album_properties_dict.get(album_id, {})
    property_key: str
    property_value_list: list[Any]
    for property_key, property_value_list in album_properties.items():
        if property_key not in existing_properties and len(property_value_list) > 0:
            return False
        existing_value_list: list[Any] = existing_properties.get(property_key, [])
        if not set(property_value_list).issubset(set(existing_value_list)):
            return False
    return True


def get_album_metadata(album_id: str, connection: sqlite3.Connection | None = None) -> AlbumMetadata | None:
    start: float = time.time()
    result: AlbumMetadata | None = __load_album_metadata(album_id=album_id, connection=connection)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"get_album_metadata for album_id [{album_id}] "
                    f"executed in [{elapsed:.3f}] "
                    f"found [{result is not None}]")
    return result


def get_artist_metadata_dict(artist_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, ArtistMetadata]:
    return __load_artist_metadata_dict(artist_id_list=artist_id_list, connection=connection)


def get_artist_roles_dict(artist_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    return __load_artist_roles_dict(artist_id_list=artist_id_list, connection=connection)


def get_artist_metadata(artist_id: str, connection: sqlite3.Connection | None = None) -> ArtistMetadata | None:
    return __load_artist_metadata(artist_id=artist_id, connection=connection)


def find_properties_by_value(
        property_value: str,
        album_property_keys: list[AlbumPropertyKey],
        connection: sqlite3.Connection | None = None) -> list[PropertyByValue]:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    select_column_list: list[str] = [m.column_name.value for m in [AlbumPropertyMetaModel.ALBUM_ID, AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY]]
    select_columns: str = ", ".join(select_column_list)
    prop_column_list: list[str] = [m.property_key for m in album_property_keys]
    prop_values_qmarks: str = __create_qmark_list(num_qmark=len(album_property_keys))
    sql: str = f"""
        SELECT
            {select_columns}
        FROM
            {TableName.ALBUM_PROPERTY_V1.value}
        WHERE
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} IN({prop_values_qmarks})
            and
            album_property_value = ?
    """
    # msgproc.log(sql)
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=sql,
        parameters=tuple(prop_column_list + [property_value]))
    result: list[PropertyByValue] = []
    for row in rows if rows else []:
        element: PropertyByValue = PropertyByValue(
            album_id=row[0],
            album_property_key=row[1],
            album_property_value=property_value)
        result.append(element)
    if connection is None:
        the_connection.close()
    return result


def find_artist_metadata_by_name(
        artist_name: str,
        offset: int,
        count: int,
        connection: sqlite3.Connection | None = None) -> list[ArtistMetadata]:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    select_column_list: list[str] = [m.column_name.value for m in ArtistMetadataModel]
    select_columns: str = ", ".join(select_column_list)
    like_value: str = f"%{artist_name}%"
    value_list: list[str] = [like_value] * 4
    sql: str = f"""
        SELECT
            {select_columns}
        FROM
            {TableName.ARTIST_METADATA_V1.value}
        WHERE
            {ArtistMetadataModel.ARTIST_ID.column_name.value} IN (
                SELECT
                    DISTINCT {ArtistMetadataModel.ARTIST_ID.column_name.value}
                FROM {TableName.ARTIST_METADATA_V1.value}
                    WHERE
                        simplify({ArtistMetadataModel.ARTIST_NAME.column_name.value}) LIKE simplify(?) OR
                        simplify({ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value}) LIKE simplify(?)
                UNION
                SELECT
                    DISTINCT {AlbumArtistMetaModel.ARTIST_ID.column_name.value}
                FROM
                    {TableName.ALBUM_ARTIST_V1.value}
                WHERE
                    {AlbumArtistMetaModel.ALBUM_ID.column_name.value} IN (
                        SELECT
                            {AlbumMetadataModel.ALBUM_ID.column_name.value}
                        FROM
                            {TableName.ALBUM_METADATA_V1.value}
                        WHERE
                            simplify({AlbumMetadataModel.ALBUM_DISPLAY_ARTIST.column_name.value}) LIKE simplify(?) OR
                            simplify({AlbumMetadataModel.ALBUM_ARTIST.column_name.value}) LIKE simplify(?)))
        LIMIT ? OFFSET ?;
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=sql,
        parameters=tuple(value_list + [count, offset]))
    result: list[ArtistMetadata] = []
    for row in rows if rows else []:
        artist: ArtistMetadata = __artist_metadata_by_row(row=row)
        result.append(artist)
    if connection is None:
        the_connection.close()
    return result


def get_kv_item(
        partition: str,
        key: str,
        connection: sqlite3.Connection | None = None) -> KeyValueItem | None:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    res: KeyValueItem | None = get_key_value_item(
        partition=partition,
        key=key,
        kv_loader=lambda partition, key: __load_key_value_item(
            partition=partition,
            key=key,
            connection=the_connection))
    if connection is None:
        the_connection.close()
    return res


def get_kv_items_by_value(
        partition: str,
        value: str,
        connection: sqlite3.Connection | None = None) -> list[KeyValueItem]:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    sql: str = f"""
        SELECT
            {KeyValueCacheColumnName.ITEM_KEY.value},
            {KeyValueCacheColumnName.CREATED_TIMESTAMP.value},
            {KeyValueCacheColumnName.UPDATED_TIMESTAMP.value}
        FROM
            {TableName.KV_CACHE_V1.value}
        WHERE
            {KeyValueCacheColumnName.ITEM_PARTITION.value} = ?
            AND {KeyValueCacheColumnName.ITEM_VALUE.value} = ?
    """
    t = (partition, value)
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=sql,
        parameters=t)
    kv_list: list[KeyValueItem] = []
    for row in rows if rows else []:
        curr: KeyValueItem = KeyValueItem(
            partition=partition,
            key=row[0],
            value=value,
            created_timestamp=row[1],
            updated_timestamp=row[2])
        kv_list.append(curr)
    return kv_list


def get_kv_partition_count(
        partition: str,
        connection: sqlite3.Connection | None = None) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    sql: str = f"""
        SELECT COUNT(*)
        FROM {TableName.KV_CACHE_V1.value}
        WHERE {KeyValueCacheColumnName.ITEM_PARTITION.value} = ?
    """
    t = (partition,)
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=sql,
        parameters=t)
    if not rows:
        raise PersistenceException(f"get_kv_partition_count cannot get count for [{partition}]")
    if len(rows) == 0 or len(rows) > 1:
        raise PersistenceException(f"get_kv_partition_count count should return 1 row for [{partition}] (we got [{len(rows)}])")
    cnt: int = rows[0][0]
    return cnt


def get_table_count(
        table_name: TableName,
        connection: sqlite3.Connection | None = None) -> int:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    q: str = sqlhelper.create_simple_count_sql(table_name=table_name.value)
    rows: list[Any] = sqlite3util.get_sqlite3_selector(the_connection)(sql=q, parameters=())
    if not rows:
        raise PersistenceException(f"get_table_count for [{table_name.value}] did not return any result")
    if len(rows) > 1:
        raise PersistenceException(f"get_table_count multiple results not allowed when requesting a count for [{table_name.value}]")
    res: int = rows[0][0]
    if connection is None:
        the_connection.close()
    return res


def get_working_connection(provided: sqlite3.Connection | None = None, timeout_seconds: float = 5.0) -> sqlite3.Connection:
    return provided if provided is not None else __get_connection(timeout_seconds=timeout_seconds)


def __load_song_metadata(song_id: str, connection: sqlite3.Connection | None = None) -> SongMetadata | None:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    t = ((song_id,))
    q: str = sqlhelper.create_simple_select_sql(
        table_name=TableName.SONG_METADATA_V1.value,
        select_column_list=[m.column_name.value for m in SongMetadataModel],
        where_column_list=[
            SongMetadataModel.SONG_ID.column_name.value])
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=t)
    if connection is None:
        the_connection.close()
    if not rows:
        return None
    if len(rows) > 1:
        raise PersistenceException(f"Multiple {TableName.SONG_METADATA_V1.value} records for [{song_id}]")
    row: Any = rows[0]
    result: SongMetadata = __song_metadata_by_row(row=row)
    return result


def __load_song_metadata_dict(song_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, SongMetadata]:
    if song_id_list is None or len(song_id_list) == 0:
        # just return an empty dict
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(song_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(song_id_list))
    q: str = f"""
    SELECT
        {', '.join([m.column_name.value for m in SongMetadataModel])}
    FROM
        {TableName.SONG_METADATA_V1.value}
    WHERE
        {SongMetadataModel.SONG_ID.column_name.value} IN ({qmarks})
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, SongMetadata] = {}
    for row in (rows if rows else []):
        curr: SongMetadata = __song_metadata_by_row(row=row)
        result[curr.song_id] = curr
    return result


def __load_album_metadata(album_id: str, connection: sqlite3.Connection | None = None) -> AlbumMetadata | None:
    res: dict[str, AlbumMetadata] = __load_album_metadata_dict(album_id_list=[album_id], connection=connection)
    if res and len(res) > 1:
        raise PersistenceException(f"__load_album_metadata only one record is expected for [{album_id}]")
    return res[album_id] if res and album_id in res else None


def __load_album_metadata_dict(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, AlbumMetadata]:
    if len(album_id_list if album_id_list else []) == 0:
        # just return an empty dict
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    t = tuple(album_id_list)
    qmarks: str = __create_qmark_list(len(album_id_list))
    q: str = f"""
    SELECT
        {', '.join([m.column_name.value for m in AlbumMetadataModel])}
    FROM
        {TableName.ALBUM_METADATA_V1.value}
    WHERE
        {AlbumMetadataModel.ALBUM_ID.column_name.value} IN ({qmarks})
    """
    # msgproc.log(f"__load_album_metadata_dict query [{q}] with parameters [{t}]")
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=t)
    if connection is None:
        the_connection.close()
    res: dict[str, AlbumMetadata] = {}
    for row in (rows if rows else []):
        curr: AlbumMetadata = __album_metadata_by_row(row=row)
        res[curr.album_id] = curr
    return res


def __load_album_properties_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, dict[str, list[Any]]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {AlbumPropertyMetaModel.ALBUM_ID.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
        FROM
            {TableName.ALBUM_PROPERTY_V1.value}
        WHERE
            {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} IN ({qmarks})
        ORDER BY
            {AlbumPropertyMetaModel.ALBUM_ID.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, dict[str, list[Any]]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        property_key: str = row[1]
        property_value: Any = row[2]
        properties: dict[str, list[Any]] = result.setdefault(album_id, {})
        properties.setdefault(property_key, []).append(property_value)
    return result


def __load_album_artists_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[ArtistFromAlbum]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ARTIST_ID.value},
            {ColumnName.ARTIST_NAME.value}
        FROM
            {TableName.ALBUM_ARTIST_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ID.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[ArtistFromAlbum]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        result.setdefault(album_id, []).append(ArtistFromAlbum(
            album_id=album_id,
            artist_id=row[1],
            artist_name=row[2]))
    return result


def __load_song_album_artists_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongAlbumArtistEntry]]:
    if song_id_list is None or len(song_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(song_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(song_id_list))
    q: str = f"""
        SELECT
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value}
        FROM
            {TableName.SONG_ALBUM_ARTIST_V1.value}
        WHERE
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value} IN ({qmarks})
        ORDER BY
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value},
            {ColumnName.ID.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[SongAlbumArtistEntry]] = {}
    for row in rows if rows else []:
        song_id: str = row[0]
        result.setdefault(song_id, []).append(SongAlbumArtistEntry(
            song_album_artist_id=row[1],
            song_album_id=row[2]))
    return result


def __load_song_artists_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongArtistEntry]]:
    if song_id_list is None or len(song_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(song_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(song_id_list))
    q: str = f"""
        SELECT
            {SongArtistMetaModel.SONG_ID.column_name.value},
            {SongArtistMetaModel.SONG_ARTIST_ID.column_name.value},
            {SongArtistMetaModel.SONG_ALBUM_ID.column_name.value}
        FROM
            {TableName.SONG_ARTIST_V1.value}
        WHERE
            {SongArtistMetaModel.SONG_ID.column_name.value} IN ({qmarks})
        ORDER BY
            {SongArtistMetaModel.SONG_ID.column_name.value},
            {ColumnName.ID.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[SongArtistEntry]] = {}
    for row in rows if rows else []:
        song_id: str = row[0]
        result.setdefault(song_id, []).append(SongArtistEntry(
            song_artist_id=row[1],
            song_album_id=row[2]))
    return result


def __load_song_contributors_dict(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[SongContributorEntry]]:
    if song_id_list is None or len(song_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(song_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(song_id_list))
    q: str = f"""
        SELECT
            {SongContributorMetaModel.SONG_ID.column_name.value},
            {SongContributorMetaModel.SONG_ARTIST_ID.column_name.value},
            {SongContributorMetaModel.SONG_CONTRIBUTOR_ROLE.column_name.value},
            {SongContributorMetaModel.SONG_CONTRIBUTOR_SUB_ROLE.column_name.value},
            {SongContributorMetaModel.SONG_ALBUM_ID.column_name.value}
        FROM
            {TableName.SONG_CONTRIBUTOR_V1.value}
        WHERE
            {SongContributorMetaModel.SONG_ID.column_name.value} IN ({qmarks})
        ORDER BY
            {SongContributorMetaModel.SONG_ID.column_name.value},
            {ColumnName.ID.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[SongContributorEntry]] = {}
    for row in rows if rows else []:
        song_id: str = row[0]
        result.setdefault(song_id, []).append(SongContributorEntry(
            song_artist_id=row[1],
            song_contributor_role=row[2],
            song_contributor_sub_role=row[3],
            song_album_id=row[4]))
    return result


def __load_album_genres_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_GENRE.value}
        FROM
            {TableName.ALBUM_GENRE_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_GENRE.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[str]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        album_genre: str = row[1]
        result.setdefault(album_id, []).append(album_genre)
    return result


def __load_album_discs_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[DiscTitle]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.DISC_NUM.value},
            {ColumnName.DISC_TITLE.value}
        FROM
            {TableName.ALBUM_DISC_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.DISC_NUM.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[DiscTitle]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        disc_num: int = int(row[1])
        disc_title: str | None = row[2]
        title: str = disc_title if disc_title is not None else f"Disc {disc_num}"
        has_title: bool = bool(disc_title) and disc_title != f"Disc {disc_num}"
        result.setdefault(album_id, []).append(DiscTitle(
            disc_num=disc_num,
            title=title,
            has_title=has_title))
    return result


def __load_album_moods_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_MOOD.value}
        FROM
            {TableName.ALBUM_MOOD_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_MOOD.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[str]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        album_mood: str = row[1]
        result.setdefault(album_id, []).append(album_mood)
    return result


def __load_album_release_types_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_RELEASE_TYPE.value}
        FROM
            {TableName.ALBUM_RELEASE_TYPE_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_RELEASE_TYPE.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[str]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        album_release_type: str = row[1]
        result.setdefault(album_id, []).append(album_release_type)
    return result


def __load_album_record_labels_dict(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    if album_id_list is None or len(album_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(album_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(album_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_RECORD_LABEL.value}
        FROM
            {TableName.ALBUM_RECORD_LABEL_V1.value}
        WHERE
            {ColumnName.ALBUM_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ALBUM_ID.value},
            {ColumnName.ALBUM_RECORD_LABEL.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[str]] = {}
    for row in rows if rows else []:
        album_id: str = row[0]
        album_record_label: str = row[1]
        result.setdefault(album_id, []).append(album_record_label)
    return result


def load_album_song_metadata_list(album_id_list: list[str], connection: sqlite3.Connection | None = None) -> dict[str, list[SongMetadata]]:
    if len(album_id_list if album_id_list else []) == 0:
        # just return an empty dict
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    t = tuple(album_id_list)
    qmarks: str = __create_qmark_list(len(album_id_list))
    q: str = f"""
    SELECT
        {', '.join([m.column_name.value for m in SongMetadataModel])}
    FROM
        {TableName.SONG_METADATA_V1.value}
    WHERE
        {SongMetadataModel.SONG_ALBUM_ID.column_name.value} IN ({qmarks})
    ORDER BY
        {SongMetadataModel.SONG_DISC_NUMBER.column_name.value}, {SongMetadataModel.SONG_TRACK.column_name.value}
    """
    # msgproc.log(f"__load_album_song_metadata_list query [{q}] with parameters [{t}]")
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=t)
    if connection is None:
        the_connection.close()
    res: dict[str, list[SongMetadata]] = defaultdict(list)
    for row in (rows if rows else []):
        curr: SongMetadata = __song_metadata_by_row(row=row)
        res[curr.album_id].append(curr)
    return res


def __load_artist_metadata_dict(
        artist_id_list: list[str],
        connection: sqlite3.Connection | None) -> dict[str, ArtistMetadata]:
    if artist_id_list is None or len(artist_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(artist_id_list)
    select_column_list: list[str] =[m.column_name.value for m in ArtistMetadataModel]
    qmarks: str = __create_qmark_list(num_qmark=len(artist_id_list))
    q: str = f"""
        SELECT {', '.join(select_column_list)}
        FROM {TableName.ARTIST_METADATA_V1.value}
        WHERE {ArtistMetadataModel.ARTIST_ID.column_name.value} IN ({qmarks})
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, ArtistMetadata] = {}
    for row in rows if rows else []:
        curr: ArtistMetadata = __artist_metadata_by_row(row=row)
        result[curr.artist_id] = curr
    return result


def __load_artist_metadata(artist_id: str, connection: sqlite3.Connection | None) -> ArtistMetadata | None:
    artist_dict: dict[str, ArtistMetadata] = __load_artist_metadata_dict(artist_id_list=[artist_id], connection=connection)
    md: ArtistMetadata | None = artist_dict.get(artist_id)
    return md


def __load_artist_roles_dict(
        artist_id_list: list[str],
        connection: sqlite3.Connection | None = None) -> dict[str, list[str]]:
    if artist_id_list is None or len(artist_id_list) == 0:
        return {}
    the_connection: sqlite3.Connection = get_working_connection(connection)
    parameters = tuple(artist_id_list)
    qmarks: str = __create_qmark_list(num_qmark=len(artist_id_list))
    q: str = f"""
        SELECT
            {ColumnName.ARTIST_ID.value},
            {ColumnName.ARTIST_ROLE.value}
        FROM
            {TableName.ARTIST_ROLE_V1.value}
        WHERE
            {ColumnName.ARTIST_ID.value} IN ({qmarks})
        ORDER BY
            {ColumnName.ARTIST_ID.value},
            {ColumnName.ARTIST_ROLE.value}
    """
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=parameters)
    if connection is None:
        the_connection.close()
    result: dict[str, list[str]] = {}
    for row in rows if rows else []:
        artist_id: str = row[0]
        artist_role: str = row[1]
        result.setdefault(artist_id, []).append(artist_role)
    return result


def __load_artist_roles(artist_id: str, connection: sqlite3.Connection | None = None) -> list[ArtistRole]:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    t = (artist_id,)
    q: str = sqlhelper.create_simple_select_sql(
        table_name=TableName.ARTIST_ROLE_V1.value,
        select_column_list=[
            ColumnName.ARTIST_ID.value,
            ColumnName.ARTIST_ROLE.value
        ],
        where_column_list=[
            ColumnName.ARTIST_ID.value
        ])
    rows: list[Any] = __get_sqlite3_selector(the_connection)(
        sql=q,
        parameters=t)
    if connection is None:
        the_connection.close()
    result: list[ArtistRole] = []
    for row in rows if rows else []:
        entry: ArtistRole = ArtistRole(
            artist_id=row[0],
            artist_role=row[1])
        result.append(entry)
    return result


def __update_kv_item(
        partition: str,
        key: str,
        value: str,
        update_timestamp: datetime.datetime,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> None:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    update_kv_item_v1(
        sql_executor=__get_sqlite3_executor(the_connection),
        partition=partition,
        key=key,
        value=value,
        update_timestamp=update_timestamp)
    if do_commit or connection is None:
        commit(connection=the_connection)
    if connection is None:
        the_connection.close()


def __load_key_value_item(
        partition: str,
        key: str,
        connection: sqlite3.Connection | None = None) -> KeyValueItem | None:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    res: KeyValueItem | None = load_kv_item_v1(
        sql_selector=__get_sqlite3_selector(connection),
        partition=partition,
        key=key)
    if connection is None:
        the_connection.close()
    return res


def delete_album_metadata(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    __delete_album_metadata_from_db(
        album_id=album_id,
        connection=connection,
        do_commit=do_commit)


def delete_album_metadata_not_in(
        album_id_list: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    if album_id_list is None or len(album_id_list) == 0:
        sql: str = f"""
            DELETE FROM
                {TableName.ALBUM_METADATA_V1.value}
        """
        data: tuple[Any, ...] = ()
    else:
        qmark_list: str = __create_qmark_list(num_qmark=len(album_id_list))
        sql = f"""
            DELETE FROM
                {TableName.ALBUM_METADATA_V1.value}
            WHERE
                {ColumnName.ALBUM_ID.value} NOT IN ({qmark_list})
        """
        data = tuple(album_id_list)
    result: int = __execute_update(
        sql=sql,
        data=data,
        connection=the_connection,
        do_commit=False)
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return result


def delete_artist_metadata_not_in(
        artist_id_list: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    if artist_id_list is None or len(artist_id_list) == 0:
        sql: str = f"""
            DELETE FROM
                {TableName.ARTIST_METADATA_V1.value}
        """
        data: tuple[Any, ...] = ()
    else:
        qmark_list: str = __create_qmark_list(num_qmark=len(artist_id_list))
        sql = f"""
            DELETE FROM
                {TableName.ARTIST_METADATA_V1.value}
            WHERE
                {ColumnName.ARTIST_ID.value} NOT IN ({qmark_list})
        """
        data = tuple(artist_id_list)
    result: int = __execute_update(
        sql=sql,
        data=data,
        connection=the_connection,
        do_commit=False)
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return result


def delete_song_metadata_not_in(
        song_id_list: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    if song_id_list is None or len(song_id_list) == 0:
        sql: str = f"""
            DELETE FROM
                {TableName.SONG_METADATA_V1.value}
        """
        data: tuple[Any, ...] = ()
    else:
        qmark_list: str = __create_qmark_list(num_qmark=len(song_id_list))
        sql = f"""
            DELETE FROM
                {TableName.SONG_METADATA_V1.value}
            WHERE
                {ColumnName.SONG_ID.value} NOT IN ({qmark_list})
        """
        data = tuple(song_id_list)
    result: int = __execute_update(
        sql=sql,
        data=data,
        connection=the_connection,
        do_commit=False)
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return result


class InMode(Enum):
    IN = 1
    NOT_IN = 2


def delete_song_list_not_in(
        album_id: str,
        song_list: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return delete_by_parent_id_and_id_in_list(
        table_name=TableName.SONG_METADATA_V1,
        parent_id_column_name=SongMetadataModel.SONG_ALBUM_ID.column_name,
        parent_id=album_id,
        id_column_name=SongMetadataModel.SONG_ID.column_name,
        id_list=song_list if song_list else [],
        in_mode=InMode.NOT_IN,
        connection=connection,
        do_commit=do_commit)


def delete_by_parent_id_and_id_in_list(
        table_name: TableName,
        parent_id_column_name: ColumnName,
        parent_id: str,
        id_column_name: ColumnName,
        id_list: list[str],
        in_mode: InMode,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    if not in_mode or in_mode not in [InMode.IN, InMode.NOT_IN]:
        raise PersistenceException("delete_by_parent_id_and_id_in_list in_mode must be specified")
    the_connection: sqlite3.Connection = get_working_connection(connection)
    res: int = 0
    if len(id_list) > 0:
        qm: str = __create_qmark_list(num_qmark=len(id_list))
        q: str = f"""
        DELETE FROM {table_name.value}
        WHERE
            {parent_id_column_name.value} = ?
            AND {id_column_name.value} {'IN' if in_mode == InMode.IN else 'NOT IN'} ({qm})
        """
        t = tuple([parent_id] + id_list)
        res += __get_sqlite3_executor(the_connection)(
            sql=q,
            data=t,
            do_commit=False)
        if do_commit or connection is None:
            commit(connection=the_connection)
    if connection is None:
        the_connection.close()
    return res


def delete_artist_metadata(
        artist_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False):
    __delete_artist_metadata_from_db(
        artist_id=artist_id,
        connection=connection,
        do_commit=do_commit)


def __delete_album_metadata_from_db(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    the_connection: sqlite3.Connection = get_working_connection(connection)
    q: str = sqlhelper.create_simple_delete_sql(
        table_name=TableName.ALBUM_METADATA_V1.value,
        where_column_list=[ColumnName.ALBUM_ID.value])
    t = (album_id,)
    __get_sqlite3_executor(the_connection)(
        sql=q,
        data=t,
        do_commit=False)
    if do_commit or connection is None:
        commit(connection=the_connection)
    if connection is None:
        the_connection.close()


def delete_by_key(
        table_name: TableName,
        column_list: list[ColumnName],
        values: list[Any],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    if column_list is None or values is None:
        raise PersistenceException("delete_by_key invalid arguments "
                        f"column_list empty [{column_list is None or len(column_list) == 0}] "
                        f"values empty [{values is None or len(values) == 0}]")
    if (len(column_list) if column_list else 0) != (len(values) if values else 0):
        raise PersistenceException("delete_by_key invalid arguments "
                        f"len(column_list) [{len(column_list) if column_list else 0}] "
                        f"len(values) [{len(values) if values else 0}]")
    the_connection: sqlite3.Connection = get_working_connection(connection)
    q: str = sqlhelper.create_simple_delete_sql(
        table_name=table_name.value,
        where_column_list=[x.value for x in column_list])
    t = tuple(values)
    res: int = __get_sqlite3_executor(the_connection)(
        sql=q,
        data=t,
        do_commit=False)
    if connection is None:
        # connection not provided, we commit
        commit(connection=the_connection)
        the_connection.close()
    else:
        if do_commit:
            commit(connection=connection)
    return res


def __delete_album_artists(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_ARTIST_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_album_discs(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_DISC_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_album_genres(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_GENRE_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_album_record_labels(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_RECORD_LABEL_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_album_moods(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_MOOD_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_album_release_types(
        album_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    return __delete_from_table(
        table_name=TableName.ALBUM_RELEASE_TYPE_V1,
        column_list=[ColumnName.ALBUM_ID],
        data_list=[album_id],
        connection=connection,
        do_commit=do_commit)


def __delete_from_table(
        table_name: TableName,
        column_list: list[ColumnName],
        data_list: list[Any],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False) -> int:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    q: str = sqlhelper.create_simple_delete_sql(
        table_name=table_name.value,
        where_column_list=[x.value for x in column_list])
    t = tuple(data_list)
    delete_count: int = __get_sqlite3_executor(the_connection)(
        sql=q,
        data=t,
        do_commit=False)
    if connection is None:
        # connection not provided, commit enforced
        commit(connection=the_connection)
        the_connection.close()
    else:
        # commit if requested
        if do_commit:
            commit(connection=connection)
    return delete_count


def __delete_artist_metadata_from_db(
        artist_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = False):
    the_connection: sqlite3.Connection = get_working_connection(connection)
    q: str = sqlhelper.create_simple_delete_sql(
        table_name=TableName.ARTIST_METADATA_V1.value,
        where_column_list=[ColumnName.ARTIST_ID.value])
    t = (artist_id,)
    __get_sqlite3_executor(the_connection)(
        sql=q,
        data=t,
        do_commit=False)
    if connection is None:
        # connection not provided, we commit
        commit(connection=the_connection)
        the_connection.close()
    else:
        # commit if requested
        if do_commit:
            commit(connection=connection)


def _delete_kv_item_from_db(
        partition: str,
        key: str, connection: sqlite3.Connection | None = None):
    the_connection: sqlite3.Connection = get_working_connection(connection)
    delete_kv_item_v1(
        sql_executor=__get_sqlite3_executor(the_connection),
        partition=partition,
        key=key)
    if connection is None:
        the_connection.close()


def save_album_properties(
        album_id: str,
        properties: dict[str, list[Any]],
        delete_all: bool = False,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    res: int = 0
    # delete?
    if delete_all:
        res += delete_by_key(
            table_name=TableName.ALBUM_PROPERTY_V1,
            column_list=[AlbumPropertyMetaModel.ALBUM_ID.column_name],
            values=[album_id],
            connection=the_connection,
            do_commit=False)
    else:
        res += delete_by_parent_id_and_id_in_list(
            table_name=TableName.ALBUM_PROPERTY_V1,
            parent_id_column_name=AlbumPropertyMetaModel.ALBUM_ID.column_name,
            parent_id=album_id,
            id_column_name=AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name,
            id_list=list(properties.keys()),
            in_mode=InMode.IN,
            connection=the_connection,
            do_commit=False)
    # store new values
    ins_sql: str = sqlhelper.create_simple_insert_sql(
        table_name=TableName.ALBUM_PROPERTY_V1.value,
        column_list=[AlbumPropertyMetaModel.ALBUM_ID.column_name.value,
                     AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value,
                     AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value])
    k: str
    v: list[str]
    for k, v in properties.items():
        p: str
        # avoid duplications.
        for p in set(v):
            # skip None
            # skip empty strings
            if p is None or (isinstance(p, str) and len(p) == 0):
                continue
            res += __execute_update(
                sql=ins_sql,
                data=(album_id, k, p),
                connection=the_connection,
                do_commit=False)
    # final checks
    if connection is None or do_commit:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return res


def save_song_metadata(
        song_metadata: SongMetadata,
        existing_song_metadata: SongMetadata | None = None,
        context: str | None = None,
        force_insert: bool = False,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> tuple[SongMetadata, SaveMode]:
    start: float = time.time()
    result: SongMetadata
    saveMode: SaveMode
    result, saveMode = __save_song_metadata(
        song_metadata=song_metadata,
        force_insert=force_insert,
        existing_song_metadata=existing_song_metadata,
        connection=connection,
        do_commit=do_commit)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"save_song_metadata for song_id [{song_metadata.song_id}] "
                    f"context [{context}] "
                    f"force_insert [{force_insert}] "
                    f"mode [{saveMode}] "
                    f"executed in [{elapsed:.3f}]")
    return (result, saveMode)


def __save_song_metadata(
        song_metadata: SongMetadata,
        force_insert: bool = False,
        existing_song_metadata: SongMetadata | None = None,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> tuple[SongMetadata, SaveMode]:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    if existing_song_metadata is not None:
        # we cannot force insert
        force_insert = False
    else:
        existing_song_metadata = (_get_song_metadata_by_song_id(song_id=song_metadata.song_id, connection=the_connection)
                                  if not force_insert
                                  else None)
    if existing_song_metadata:
        # update
        updated_metadata: SongMetadata = metadata_converter.update_song_metadata(
            existing_metadata=existing_song_metadata,
            song_metadata=song_metadata)
        set_values: list[Any] = [updated_metadata.get_value(x) for x in __song_metadata_model_non_pk_list]
        where_values: list[Any] = [updated_metadata.get_value(x) for x in __song_metadata_model_pk_list]
        update_sql: str = sqlhelper.create_simple_update_sql(
            table_name=TableName.SONG_METADATA_V1.value,
            set_column_list=__song_metadata_model_non_pk_column_names,
            where_column_list=__song_metadata_model_pk_column_names)
        update_values = tuple(set_values + where_values)
        upd_res: int = 0
        upd_res += __execute_update(
            sql=update_sql,
            data=update_values,
            connection=the_connection,
            do_commit=do_commit)
        if upd_res != 1:
            msgproc.log(f"__save_song_metadata could not update with song_id [{song_metadata.song_id}] "
                        f"upd_res [{upd_res}]")
        if connection is None:
            the_connection.close()
        return (updated_metadata, SaveMode.UPDATED)
    else:
        # set timestamps
        song_metadata.set_value(SongMetadataModel.CREATED_TIMESTAMP, datetime_util.now())
        song_metadata.set_value(SongMetadataModel.UPDATED_TIMESTAMP, datetime_util.now())
        # insert
        ins_res: int = __insert_song_metadata(
            song_metadata=song_metadata,
            connection=the_connection,
            do_commit=do_commit)
        if ins_res != 1:
            msgproc.log(f"__save_song_metadata could not insert with song_id [{song_metadata.song_id}] "
                        f"ins_res [{ins_res}]")
        if connection is None:
            the_connection.close()
        return (song_metadata, SaveMode.INSERTED)


def delete_song_contributors_not_in(
        song_id: str,
        song_contributor_list: list[SongContributor],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    id_list: list[str] = [x.artist_id for x in song_contributor_list]
    return delete_song_contributor_not_in(
        table_name=TableName.SONG_CONTRIBUTOR_V1,
        song_id=song_id,
        id_list=id_list,
        song_id_column_name=SongContributorMetaModel.SONG_ID.column_name,
        contributor_id_column_name=SongContributorMetaModel.SONG_ARTIST_ID.column_name,
        connection=connection,
        do_commit=do_commit)


def delete_song_artists_not_in(
        song_id: str,
        song_artist_list: list[SongArtist],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    id_list: list[str] = [x.artist_id for x in song_artist_list]
    return delete_song_contributor_not_in(
        table_name=TableName.SONG_ARTIST_V1,
        song_id=song_id,
        id_list=id_list,
        song_id_column_name=SongArtistMetaModel.SONG_ID.column_name,
        contributor_id_column_name=SongArtistMetaModel.SONG_ARTIST_ID.column_name,
        connection=connection,
        do_commit=do_commit)


def delete_song_album_artists_not_in(
        song_id: str,
        song_album_artist_list: list[SongArtist],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    id_list: list[str] = [x.artist_id for x in song_album_artist_list]
    return delete_song_contributor_not_in(
        table_name=TableName.SONG_ALBUM_ARTIST_V1,
        song_id=song_id,
        id_list=id_list,
        song_id_column_name=SongAlbumArtistMetaModel.SONG_ID.column_name,
        contributor_id_column_name=SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name,
        connection=connection,
        do_commit=do_commit)


def delete_song_contributor_not_in(
        table_name: TableName,
        song_id: str,
        id_list: list[str],
        song_id_column_name: ColumnName,
        contributor_id_column_name: ColumnName,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    qmark_list: str = __create_qmark_list(len(id_list))
    sql: str = f"""
        DELETE FROM
            {table_name.value}
        WHERE
            {song_id_column_name.value} = ?
            AND {contributor_id_column_name.value} NOT IN ({qmark_list})
    """
    values = tuple([song_id] + id_list)
    # delete
    res: int = __execute_update(sql=sql, data=values, connection=the_connection, do_commit=False)
    # commit if requested
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return res


def delete_song_artists(
        song_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return delete_by_key(
        table_name=TableName.SONG_ARTIST_V1,
        column_list=[SongArtistMetaModel.SONG_ID.column_name],
        values=[song_id],
        connection=connection,
        do_commit=do_commit)


def save_song_contributor_list(
        song_id,
        album_id: str,
        song_contributor_list: list[SongContributor],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    delete_song_contributors_not_in(
        song_id=song_id,
        song_contributor_list=song_contributor_list,
        connection=the_connection,
        do_commit=False)
    res: int = 0
    curr: SongContributor
    for curr in song_contributor_list if song_contributor_list else []:
        res += save_song_contributor(
            song_id=song_id,
            album_id=album_id,
            song_artist_id=curr.artist_id,
            artist_role=curr.role,
            artist_sub_role=curr.sub_role,
            connection=the_connection,
            do_commit=False)
    # commit if requested
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return res


def save_song_artist_list(
        song_id,
        album_id: str,
        song_artist_list: list[SongArtist],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    delete_song_artists_not_in(
        song_id=song_id,
        song_artist_list=song_artist_list,
        connection=the_connection,
        do_commit=False)
    res: int = 0
    curr: SongArtist
    for curr in song_artist_list if song_artist_list else []:
        res += save_song_artist(
            song_id=song_id,
            album_id=album_id,
            song_artist_id=curr.artist_id,
            connection=the_connection,
            do_commit=False)
    # commit if requested
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return res


def save_song_album_artist_list(
        song_id,
        album_id: str,
        song_album_artist_list: list[SongArtist],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    delete_song_album_artists_not_in(
        song_id=song_id,
        song_album_artist_list=song_album_artist_list,
        connection=the_connection,
        do_commit=False)
    res: int = 0
    curr: SongArtist
    for curr in song_album_artist_list if song_album_artist_list else []:
        res += save_song_album_artist(
            song_id=song_id,
            album_id=album_id,
            song_album_artist_id=curr.artist_id,
            connection=the_connection,
            do_commit=False)
    # commit if requested
    if do_commit or connection is None:
        commit(the_connection)
    if connection is None:
        the_connection.close()
    return res


def save_song_contributor(
        song_id: str,
        album_id: str,
        song_artist_id: str,
        artist_role: str,
        artist_sub_role: str | None,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    sql: str = f"""
        INSERT INTO {TableName.SONG_CONTRIBUTOR_V1.value}(
            {SongContributorMetaModel.SONG_ID.column_name.value},
            {SongContributorMetaModel.SONG_ARTIST_ID.column_name.value},
            {SongContributorMetaModel.SONG_ALBUM_ID.column_name.value},
            {SongContributorMetaModel.SONG_CONTRIBUTOR_ROLE.column_name.value},
            {SongContributorMetaModel.SONG_CONTRIBUTOR_SUB_ROLE.column_name.value})
        VALUES(?, ?, ?, ?, ?)
        ON CONFLICT(
            {SongContributorMetaModel.SONG_ID.column_name.value},
            {SongContributorMetaModel.SONG_ARTIST_ID.column_name.value})
            DO UPDATE SET
                {SongContributorMetaModel.CREATED_TIMESTAMP.column_name.value} =
                    CURRENT_TIMESTAMP,
                {SongContributorMetaModel.SONG_ALBUM_ID.column_name.value} =
                    EXCLUDED.{SongArtistMetaModel.SONG_ALBUM_ID.column_name.value},
                {SongContributorMetaModel.SONG_CONTRIBUTOR_ROLE.column_name.value} =
                    EXCLUDED.{SongContributorMetaModel.SONG_CONTRIBUTOR_ROLE.column_name.value},
                {SongContributorMetaModel.SONG_CONTRIBUTOR_SUB_ROLE.column_name.value} =
                    EXCLUDED.{SongContributorMetaModel.SONG_CONTRIBUTOR_SUB_ROLE.column_name.value}
    """
    res: int = __execute_update(
        sql=sql,
        data=(song_id, song_artist_id, album_id, artist_role, artist_sub_role),
        connection=the_connection,
        do_commit=do_commit if connection else True)
    if connection is None:
        the_connection.close()
    return res


def save_song_artist(
        song_id: str,
        album_id: str,
        song_artist_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    sql: str = f"""
        INSERT INTO {TableName.SONG_ARTIST_V1.value}(
            {SongArtistMetaModel.SONG_ID.column_name.value},
            {SongArtistMetaModel.SONG_ARTIST_ID.column_name.value},
            {SongArtistMetaModel.SONG_ALBUM_ID.column_name.value})
        VALUES(?, ?, ?)
        ON CONFLICT(
            {SongArtistMetaModel.SONG_ID.column_name.value},
            {SongArtistMetaModel.SONG_ARTIST_ID.column_name.value})
            DO UPDATE SET
                {SongArtistMetaModel.CREATED_TIMESTAMP.column_name.value} =
                    CURRENT_TIMESTAMP,
                {SongArtistMetaModel.SONG_ALBUM_ID.column_name.value} =
                    EXCLUDED.{SongArtistMetaModel.SONG_ALBUM_ID.column_name.value}
    """
    res: int = __execute_update(
        sql=sql,
        data=(song_id, song_artist_id, album_id),
        connection=the_connection,
        do_commit=do_commit if connection else True)
    if connection is None:
        the_connection.close()
    return res


def save_song_album_artist(
        song_id: str,
        album_id: str,
        song_album_artist_id: str,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    sql: str = f"""
        INSERT INTO {TableName.SONG_ALBUM_ARTIST_V1.value}(
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value})
        VALUES(?, ?, ?)
        ON CONFLICT(
            {SongAlbumArtistMetaModel.SONG_ID.column_name.value},
            {SongAlbumArtistMetaModel.SONG_ALBUM_ARTIST_ID.column_name.value})
            DO UPDATE SET
                {SongAlbumArtistMetaModel.CREATED_TIMESTAMP.column_name.value} =
                    CURRENT_TIMESTAMP,
                {SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value} =
                    EXCLUDED.{SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value}
    """
    res: int = __execute_update(
        sql=sql,
        data=(song_id, song_album_artist_id, album_id),
        connection=the_connection,
        do_commit=do_commit if connection else True)
    if connection is None:
        the_connection.close()
    return res


def save_album_metadata(
        album_metadata: AlbumMetadata,
        context: str | None = None,
        force_insert: bool = False,
        existing_album_metadata: AlbumMetadata | None = None,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> tuple[AlbumMetadata, SaveMode]:
    start: float = time.time()
    result: AlbumMetadata
    saveMode: SaveMode
    result, saveMode = __save_album_metadata(
        album_metadata=album_metadata,
        force_insert=force_insert,
        existing_album_metadata=existing_album_metadata,
        connection=connection,
        do_commit=do_commit)
    elapsed: float = time.time() - start
    if config.get_config_param_as_bool(constants.ConfigParam.TRACE_PERSISTENCE_OPERATIONS):
        msgproc.log(f"save_album_metadata for album_id [{album_metadata.album_id}] "
                    f"context [{context}] "
                    f"force_insert [{force_insert}] "
                    f"mode [{saveMode}] "
                    f"executed in [{elapsed:.3f}]")
    return (result, saveMode)


def update_album_metadata_table(
        album_id: str,
        values: dict[AlbumMetadataModel, Any],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    sql: str = sqlhelper.create_simple_update_sql(
        table_name=TableName.ALBUM_METADATA_V1.value,
        set_column_list=[x.column_name.value for x in values],
        where_column_list=[AlbumMetadataModel.ALBUM_ID.column_name.value])
    data: tuple[Any] = tuple(list(values.values()) + [album_id])
    return __execute_update(
       sql=sql,
       data=data,
       connection=connection,
       do_commit=do_commit)


def __save_album_metadata(
        album_metadata: AlbumMetadata,
        force_insert: bool = False,
        existing_album_metadata: AlbumMetadata | None = None,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> tuple[AlbumMetadata, SaveMode]:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    if existing_album_metadata is not None:
        # we cannot force insert
        force_insert = False
    else:
        existing_album_metadata = (get_album_metadata(album_id=album_metadata.album_id, connection=the_connection)
                                   if not force_insert
                                   else None)
    if existing_album_metadata:
        # update
        updated_metadata: AlbumMetadata = metadata_converter.update_album_metadata(
            existing_metadata=existing_album_metadata,
            album_metadata=album_metadata)
        set_values: list[Any] = [updated_metadata.get_value(x) for x in __album_metadata_model_non_pk_list]
        where_values: list[Any] = [updated_metadata.get_value(x) for x in __album_metadata_model_pk_list]
        update_sql: str = sqlhelper.create_simple_update_sql(
            table_name=TableName.ALBUM_METADATA_V1.value,
            set_column_list=__album_metadata_model_non_pk_column_names,
            where_column_list=__album_metadata_model_pk_column_names)
        update_values = tuple(set_values + where_values)
        upd_res: int = __execute_update(
            sql=update_sql,
            data=update_values,
            connection=the_connection,
            do_commit=do_commit)
        if upd_res != 1:
            msgproc.log(f"__save_album_metadata could not update with album_id [{album_metadata.album_id}] "
                        f"upd_res [{upd_res}]")
        if connection is None:
            the_connection.commit()
            the_connection.close()
        return (updated_metadata, SaveMode.UPDATED)
    else:
        # set timestamps
        album_metadata.set_value(AlbumMetadataModel.CREATED_TIMESTAMP, datetime_util.now())
        album_metadata.set_value(AlbumMetadataModel.UPDATED_TIMESTAMP, datetime_util.now())
        # insert
        ins_res: int = __insert_album_metadata(
            album_metadata=album_metadata,
            connection=the_connection,
            do_commit=do_commit)
        if ins_res != 1:
            msgproc.log(f"__save_album_metadata could not insert with album_id [{album_metadata.album_id}] "
                        f"ins_res [{ins_res}]")
        if connection is None:
            the_connection.commit()
            the_connection.close()
        return (album_metadata, SaveMode.INSERTED)


def save_artist_metadata(
        artist_metadata: ArtistMetadata,
        connection: sqlite3.Connection | None = None,
        existing_metadata: ArtistMetadata | None = None,
        do_commit: bool = True) -> ArtistMetadata:
    start: float = time.time()
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    result: ArtistMetadata = __save_artist_metadata(
        artist_metadata=artist_metadata,
        connection=the_connection,
        existing_metadata=existing_metadata,
        do_commit=do_commit)
    elapsed: float = time.time() - start
    if config.get_verbose_logging():
        msgproc.log(f"save_artist_metadata for artist_id [{artist_metadata.artist_id}] executed in [{elapsed:.3f}]")
    if connection is None:
        the_connection.close()
    return result


def prune_metadata(
        table_name: TableName,
        update_timestamp: datetime.datetime,
        connection: sqlite3.Connection,
        do_commit: bool = True) -> int:
    sql: str = f"""
        DELETE FROM {table_name.value}
        WHERE {ColumnName.UPDATED_TIMESTAMP.value} < ?
    """
    return __execute_update(
        sql=sql,
        data=(update_timestamp,),
        connection=connection,
        do_commit=do_commit)


def prune_artist_metadata(
        update_timestamp: datetime.datetime,
        connection: sqlite3.Connection,
        do_commit: bool = True) -> int:
    return prune_metadata(
        table_name=TableName.ARTIST_METADATA_V1,
        update_timestamp=update_timestamp,
        connection=connection,
        do_commit=do_commit)


def prune_album_metadata(
        update_timestamp: datetime.datetime,
        connection: sqlite3.Connection,
        do_commit: bool = True) -> int:
    return prune_metadata(
        table_name=TableName.ALBUM_METADATA_V1,
        update_timestamp=update_timestamp,
        connection=connection,
        do_commit=do_commit)


def prune_song_metadata(
        update_timestamp: datetime.datetime,
        connection: sqlite3.Connection,
        do_commit: bool = True) -> int:
    return prune_metadata(
        table_name=TableName.SONG_METADATA_V1,
        update_timestamp=update_timestamp,
        connection=connection,
        do_commit=do_commit)


def __save_artist_metadata(
        artist_metadata: ArtistMetadata,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True,
        existing_metadata: ArtistMetadata | None = None) -> ArtistMetadata:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    if config.get_verbose_logging():
        msgproc.log(f"save_artist_metadata for artist_id: {artist_metadata.artist_id} "
                    f"name [{artist_metadata.artist_name}] "
                    f"musicbrainz_id [{artist_metadata.artist_musicbrainz_id}]")
    if existing_metadata is None:
        existing_metadata = get_artist_metadata(
            artist_id=artist_metadata.artist_id,
            connection=the_connection)
    if existing_metadata:
        # update
        updated_metadata: ArtistMetadata = metadata_converter.update_artist_metadata(
            existing_metadata=existing_metadata,
            artist_metadata=artist_metadata)
        set_values: list[Any] = [updated_metadata.get_value(x) for x in __artist_metadata_model_non_pk_list]
        where_values: list[Any] = [updated_metadata.get_value(x) for x in __artist_metadata_model_pk_list]
        update_sql: str = sqlhelper.create_simple_update_sql(
            table_name=TableName.ARTIST_METADATA_V1.value,
            set_column_list=__artist_metadata_model_non_pk_column_names,
            where_column_list=__artist_metadata_model_pk_column_names)
        update_values = tuple(set_values + where_values)
        __execute_update(
            sql=update_sql,
            data=update_values,
            connection=the_connection,
            do_commit=do_commit)
        if connection is None:
            the_connection.close()
        return updated_metadata
    else:
        # insert
        __insert_artist_metadata(
            artist_metadata=artist_metadata,
            connection=the_connection,
            do_commit=do_commit)
        if connection is None:
            the_connection.close()
        return artist_metadata


def save_kv_item(
        key_value_item: KeyValueItem,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    the_connection: sqlite3.Connection = get_working_connection(provided=connection)
    put_key_value_item(
        key_value_item=key_value_item,
        updater=(lambda partition, key, value, update_timestamp, do_commit: __update_kv_item(
                    partition=partition,
                    key=key,
                    value=value,
                    update_timestamp=update_timestamp,
                    connection=the_connection,
                    do_commit=do_commit)),
        creator=(lambda key_value_item, creation_timestamp, do_commit: _insert_key_value_item(
                    key_value_item=key_value_item,
                    creation_timestamp=creation_timestamp,
                    connection=the_connection,
                    do_commit=do_commit)),
        loader=(lambda partition, key: __load_key_value_item(
                    partition=partition,
                    key=key,
                    connection=the_connection)),
        do_commit=do_commit)


def __insert_song_metadata(
        song_metadata: SongMetadata,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    insert_values = tuple([song_metadata.get_value(x) for x in __song_metadata_model_list])
    insert_sql: str = sqlhelper.create_simple_insert_sql(
        table_name=TableName.SONG_METADATA_V1.value,
        column_list=__song_metadata_model_all_column_names)
    return __execute_update(
        sql=insert_sql,
        data=insert_values,
        connection=connection,
        do_commit=do_commit)


def __insert_album_metadata(
        album_metadata: AlbumMetadata,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    insert_values = tuple([album_metadata.get_value(x) for x in __album_metadata_model_list])
    insert_sql: str = sqlhelper.create_simple_insert_sql(
        table_name=TableName.ALBUM_METADATA_V1.value,
        column_list=__album_metadata_model_all_column_names)
    return __execute_update(
        sql=insert_sql,
        data=insert_values,
        connection=connection,
        do_commit=do_commit)


def __insert_artist_metadata(
        artist_metadata: ArtistMetadata,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    insert_values = tuple([artist_metadata.get_value(x) for x in __artist_metadata_model_list])
    insert_sql: str = sqlhelper.create_simple_insert_sql(
        table_name=TableName.ARTIST_METADATA_V1.value,
        column_list=__artist_metadata_model_all_column_names)
    __execute_update(
        sql=insert_sql,
        data=insert_values,
        connection=connection,
        do_commit=do_commit)


def update_artist_roles(
        artist_id: str,
        artist_roles: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    # in the end, roles must match the provided roles
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    existing: list[ArtistRole] = __load_artist_roles(artist_id=artist_id, connection=the_connection)
    existing_roles: list[str] = [x.artist_role for x in existing]
    to_add: list[str] = list(filter(lambda r: r not in existing_roles, artist_roles))
    to_delete: list[str] = list(filter(lambda r: r not in artist_roles, existing_roles))
    total_op: int = len(to_add) + len(to_delete)
    op_counter: int = 0
    # insert missing
    if len(to_add) > 0:
        insert_sql: str = sqlhelper.create_simple_insert_sql(
            table_name=TableName.ARTIST_ROLE_V1.value,
            column_list=[ColumnName.ARTIST_ID.value, ColumnName.ARTIST_ROLE.value])
        a: str
        for a in to_add:
            op_counter += 1
            __execute_update(
                sql=insert_sql,
                data=(artist_id, a),
                connection=the_connection,
                do_commit=bool(do_commit and op_counter == total_op))
    # delete removed
    if len(to_delete) > 0:
        delete_sql: str = sqlhelper.create_simple_delete_sql(
            table_name=TableName.ARTIST_ROLE_V1.value,
            where_column_list=[
                ColumnName.ARTIST_ID.value,
                ColumnName.ARTIST_ROLE.value])
        d: str
        for d in to_delete:
            # msgproc.log(f"update_artist_roles deleting [{artist_id}] [{i}]")
            op_counter += 1
            __execute_update(
                sql=delete_sql,
                data=(artist_id, d),
                connection=the_connection,
                do_commit=bool(do_commit and op_counter == total_op))
    if connection is None:
        the_connection.close()


def __insert_album_discs(
        album_id: str,
        album_discs: list[DiscTitle],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_DISC_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.DISC_NUM,
            ColumnName.DISC_TITLE,
            ColumnName.CREATED_TIMESTAMP],
        data_list=album_discs,
        column_extractor=lambda x: [
            album_id,
            x.disc_num,
            x.title,
            datetime_util.now()],
        connection=connection,
        do_commit=do_commit)


def __insert_album_genres(
        album_id: str,
        album_genres: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_GENRE_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.ALBUM_GENRE],
        data_list=album_genres,
        column_extractor=lambda x: [
            album_id,
            x],
        connection=connection,
        do_commit=do_commit)


def __insert_album_moods(
        album_id: str,
        album_moods: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_MOOD_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.ALBUM_MOOD],
        data_list=album_moods,
        column_extractor=lambda x: [
            album_id,
            x],
        connection=connection,
        do_commit=do_commit)


def __insert_album_release_types(
        album_id: str,
        album_release_types: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_RELEASE_TYPE_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.ALBUM_RELEASE_TYPE],
        data_list=album_release_types,
        column_extractor=lambda x: [
            album_id,
            x],
        connection=connection,
        do_commit=do_commit)


def __insert_album_record_labels(
        album_id: str,
        album_record_labels: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_RECORD_LABEL_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.ALBUM_RECORD_LABEL],
        data_list=album_record_labels,
        column_extractor=lambda x: [
            album_id,
            x],
        connection=connection,
        do_commit=do_commit)


def __insert_album_artists(
        album_id: str,
        album_artists: list[ArtistFromAlbum],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    return __insert_list(
        table_name=TableName.ALBUM_ARTIST_V1,
        column_list=[
            ColumnName.ALBUM_ID,
            ColumnName.ARTIST_ID,
            ColumnName.ARTIST_NAME,
            ColumnName.CREATED_TIMESTAMP],
        data_list=album_artists,
        column_extractor=lambda x: [
            album_id,
            x.artist_id,
            x.artist_name,
            datetime_util.now()],
        connection=connection,
        do_commit=do_commit)


def __insert_list(
        table_name: TableName,
        column_list: list[ColumnName],
        data_list: list[Any],
        column_extractor: Callable[[Any], list[Any]],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True):
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    insert_sql: str = sqlhelper.create_simple_insert_sql(
        table_name=table_name.value,
        column_list=[x.value for x in column_list])
    ins_count: int = 0
    curr: ArtistFromAlbum
    for curr in data_list:
        # insert
        v_list: list[Any] = column_extractor(curr)
        ins_count += __execute_update(
            sql=insert_sql,
            data=tuple(v_list),
            connection=the_connection,
            do_commit=False)
    if connection is None:
        # connection was not provided, we must commit
        commit(connection=the_connection)
        the_connection.close()
    else:
        # connection was provided, commit?
        if do_commit:
            commit(connection=the_connection)
    return ins_count


def update_album_discs(
        album_id: str,
        album_discs: list[DiscTitle],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_discs,
        delete_f=__delete_album_discs,
        insert_f=__insert_album_discs,
        connection=connection,
        do_commit=do_commit,
        context="update_album_discs")


def update_album_artists(
        album_id: str,
        album_artists: list[ArtistFromAlbum],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_artists,
        delete_f=__delete_album_artists,
        insert_f=__insert_album_artists,
        connection=connection,
        do_commit=do_commit,
        context="update_album_artists")


def update_album_genres(
        album_id: str,
        album_genres: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_genres,
        delete_f=__delete_album_genres,
        insert_f=__insert_album_genres,
        connection=connection,
        do_commit=do_commit,
        context="update_album_genres")


def update_album_record_labels(
        album_id: str,
        album_record_labels: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_record_labels,
        delete_f=__delete_album_record_labels,
        insert_f=__insert_album_record_labels,
        connection=connection,
        do_commit=do_commit,
        context="update_album_record_labels")


def update_album_moods(
        album_id: str,
        album_moods: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_moods,
        delete_f=__delete_album_moods,
        insert_f=__insert_album_moods,
        connection=connection,
        do_commit=do_commit,
        context="update_album_moods")


def update_album_release_types(
        album_id: str,
        album_release_types: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    return update_album_multivalue_table(
        album_id=album_id,
        values=album_release_types,
        delete_f=__delete_album_release_types,
        insert_f=__insert_album_release_types,
        connection=connection,
        do_commit=do_commit,
        context="update_album_release_types")


def update_album_multivalue_table(
        album_id: str,
        values: list[Any],
        delete_f: Callable[[str, sqlite3.Connection, bool], int],
        insert_f: Callable[[str, list[Any], sqlite3.Connection, bool], int],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True,
        context: str | None = None) -> int:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    try:
        delete_f(album_id, the_connection, False)
    except Exception as ex:
        msgproc.log(f"update_album_multivalue_table cannot delete album_id [{album_id}] "
                    f"context [{context}] "
                    f"for inserting values [{values}] "
                    f"due to [{type(ex)}] [{ex}]")
        raise
    ins_count: int = 0
    if values and len(values) > 0:
        try:
            ins_count += insert_f(album_id, values, the_connection, False)
        except Exception as ex:
            msgproc.log(f"update_album_multivalue_table cannot update album_id [{album_id}] "
                        f"context [{context}] "
                        f"with values [{values}] "
                        f"due to [{type(ex)}] [{ex}]")
            raise
    if connection is None:
        # we must commit and close
        commit(connection=the_connection)
        the_connection.close()
    else:
        # commit if requested
        if do_commit:
            commit(connection=connection)
    return ins_count


def purge_unknown_album_properties(
        valid_property_key_list: list[str],
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    qmarks: str = __create_qmark_list(len(valid_property_key_list))
    sql: str = f"""
        DELETE FROM
            {TableName.ALBUM_PROPERTY_V1.value}
        WHERE
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} NOT IN ({qmarks})
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    del_count: int = __get_sqlite3_executor(the_connection)(
        sql=sql,
        data=tuple(valid_property_key_list),
        do_commit=False)
    if do_commit or connection is None:
        commit(connection=the_connection)
    if connection is None:
        the_connection.close()
    return del_count


def __create_album_property_intersect() -> str:
    return (f"INTERSECT SELECT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} "
            f"FROM {TableName.ALBUM_PROPERTY_V1.value} "
            f"WHERE {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ? AND "
            f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} = ? ")


def __create_album_property_except() -> str:
    return (f"EXCEPT SELECT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} "
            f"FROM {TableName.ALBUM_PROPERTY_V1.value} "
            f"WHERE {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ? ")


def get_album_property_matching_count(
        condition_list: list[AlbumPropertyKeyValue],
        connection: sqlite3.Connection | None = None) -> int:
    values: list[str] = []
    intersections: str = ""
    curr_condition: AlbumPropertyKeyValue
    for curr_condition in condition_list if condition_list else []:
        # positive or negative?
        if curr_condition.value:
            # positive
            intersections += __create_album_property_intersect()
            values.append(curr_condition.key)
            values.append(curr_condition.value)
        else:
            # negative
            intersections += __create_album_property_except()
            values.append(curr_condition.key)
    sql: str = f"""
        SELECT
            count({AlbumMetadataModel.ALBUM_ID.column_name.value})
        FROM
            {TableName.ALBUM_METADATA_V1.value} WHERE {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} IN (
                SELECT
                    DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                    FROM {TableName.ALBUM_PROPERTY_V1.value}
        {intersections})
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=tuple(values))
    # there must be a row
    res: int
    if rows and len(rows) == 1:
        res = rows[0][0]
    else:
        # weird, unexpected
        raise PersistenceException("get_album_property_matching_count should always return a result")
    if connection is None:
        the_connection.close()
    return res


def get_one_random_album_property_matching(
        condition_list: list[AlbumPropertyKeyValue],
        connection: sqlite3.Connection | None = None) -> str | None:
    values: list[str] = []
    intersections: str = ""
    curr_condition: AlbumPropertyKeyValue
    for curr_condition in condition_list if condition_list else []:
        # positive or negative?
        if curr_condition.value:
            # positive
            intersections += __create_album_property_intersect()
            values.append(curr_condition.key)
            values.append(curr_condition.value)
        else:
            # negative
            intersections += __create_album_property_except()
            values.append(curr_condition.key)
    sql: str = f"""
        SELECT
            {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
        FROM (
            SELECT
                DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
            FROM
                {TableName.ALBUM_PROPERTY_V1.value}
            {intersections})
        ORDER BY RANDOM()
        LIMIT 1
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=tuple(values))
    # there must be a row
    res: str | None = None
    if rows and len(rows) == 1:
        res = rows[0][0]
    if connection is None:
        the_connection.close()
    return res


def get_album_property_matching(
        condition_list: list[AlbumPropertyKeyValue],
        connection: sqlite3.Connection | None = None) -> list[str]:
    values: list[str] = []
    intersections: str = ""
    curr_condition: AlbumPropertyKeyValue
    for curr_condition in condition_list if condition_list else []:
        # positive or negative?
        if curr_condition.value:
            # positive
            intersections += __create_album_property_intersect()
            values.append(curr_condition.key)
            values.append(curr_condition.value)
        else:
            # negative
            intersections += __create_album_property_except()
            values.append(curr_condition.key)
    sql: str = f"""
        SELECT
            DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
        FROM
            {TableName.ALBUM_PROPERTY_V1.value}
        {intersections}
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=tuple(values))
    # load rows and get list of album id
    res: list[str] = []
    for row in rows if rows else []:
        res.append(row[0])
    if connection is None:
        the_connection.close()
    return res


def __get_representative_album_id_by_offset(
        property_key: str,
        row_count: int,
        condition_list: list[AlbumPropertyKeyValue] | None = None,
        connection: sqlite3.Connection | None = None) -> str | None:
    # Pick a representative album for a property key with an indexed offset
    # lookup. This avoids the global ROW_NUMBER() ... ORDER BY RANDOM() sort that
    # used to be needed only to keep the cover art different for each key.
    # The offset is bounded by the row count already computed by the main
    # occurrence query, so no extra COUNT(*) query is needed here.
    # When condition_list is set, the album is chosen from the same filtered
    # universe as the main occurrence query.
    if row_count <= 0:
        return None
    values: list[str] = []
    intersections: str = ""
    curr_condition: AlbumPropertyKeyValue
    for curr_condition in condition_list if condition_list else []:
        if curr_condition.value:
            intersections += "\n" + __create_album_property_intersect()
            values.extend([curr_condition.key, curr_condition.value])
        else:
            intersections += "\n" + __create_album_property_except()
            values.append(curr_condition.key)
    album_id_column: str = AlbumPropertyMetaModel.ALBUM_ID.column_name.value
    property_key_column: str = AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value
    table_name: str = TableName.ALBUM_PROPERTY_V1.value
    if not intersections:
        pick_sql: str = (f"SELECT {album_id_column} FROM {table_name} "
                         f"WHERE {property_key_column} = ? "
                         f"LIMIT 1 OFFSET ?")
        condition_values: tuple[Any, ...] = ()
    else:
        filtered_universe: str = (f"WITH FilteredUniverse AS ("
                                  f"SELECT DISTINCT {album_id_column} FROM {table_name} "
                                  f"{intersections}) ")
        pick_sql = (f"{filtered_universe}"
                    f"SELECT apv.{album_id_column} FROM {table_name} apv "
                    f"JOIN FilteredUniverse fu ON apv.{album_id_column} = fu.{album_id_column} "
                    f"WHERE apv.{property_key_column} = ? "
                    f"LIMIT 1 OFFSET ?")
        condition_values = tuple(values)
    offset: int = secrets.randbelow(row_count)
    the_connection: sqlite3.Connection = get_working_connection(connection)
    try:
        selector = __get_sqlite3_selector(connection=the_connection)
        rows: list[Any] = selector(
            sql=pick_sql,
            parameters=condition_values + (property_key, offset))
        return rows[0][0] if rows else None
    finally:
        if connection is None:
            the_connection.close()


def get_album_property_key_occurence_list(
        condition_list: list[AlbumPropertyKeyValue],
        property_key_list: list[str] | None = None,
        connection: sqlite3.Connection | None = None) -> list[AlbumPropertyKeyOccurrence]:
    # Restrict the keys to consider, when the caller only needs a subset (e.g. the
    # enabled album property keys). None means "all keys"; an empty list means no
    # key at all (nothing to return).
    if property_key_list is not None and len(property_key_list) == 0:
        return []
    key_values: list[str] = list(property_key_list) if property_key_list is not None else []
    # NOTE: this only ever restricts the per-key aggregations, never the universe
    # count, so is_missing_for_some keeps comparing against the whole universe.
    key_filter: str = ("" if property_key_list is None
                       else (f"WHERE {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} "
                             f"IN ({__create_qmark_list(len(property_key_list))})"))
    values: list[str] = []
    if not condition_list:
        # No active filter: "FilteredUniverse" would be SELECT DISTINCT album_id
        # FROM album_property_v1, i.e. by construction every album present in the
        # table, so joining against it is a tautology that only costs a
        # materialization pass plus an automatic index. Aggregate directly.
        sql: str = f"""
            WITH UniverseStats AS (
                SELECT COUNT(DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) AS total_count
                FROM {TableName.ALBUM_PROPERTY_V1.value}
            ),
            KeyStats AS (
                SELECT
                    {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} AS p_key,
                    COUNT(DISTINCT {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}) AS unique_value_count,
                    COUNT(DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) AS album_count,
                    COUNT(*) AS row_count,
                    MIN({AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) AS representative_album_id
                FROM {TableName.ALBUM_PROPERTY_V1.value}
                {key_filter}
                GROUP BY {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value}
            ),
            KeyValueStats AS (
                SELECT p_key, MIN(val_freq) AS min_val_freq
                FROM (
                    SELECT
                        {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} AS p_key,
                        COUNT(*) AS val_freq
                    FROM {TableName.ALBUM_PROPERTY_V1.value}
                    {key_filter}
                    GROUP BY
                        {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
                        {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
                )
                GROUP BY p_key
            )
            SELECT
                k.p_key,
                k.unique_value_count,
                CASE
                    WHEN k.album_count < (SELECT total_count FROM UniverseStats) THEN 1
                    ELSE 0
                END AS is_missing_for_some,
                k.representative_album_id,
                k.row_count
            FROM KeyStats k
            JOIN KeyValueStats kv ON kv.p_key = k.p_key
            WHERE
                (k.unique_value_count > 1 OR k.album_count < (SELECT total_count FROM UniverseStats))
                AND kv.min_val_freq < (SELECT total_count FROM UniverseStats)
            ORDER BY k.p_key;
        """
    else:
        # Active filter: first restrict the universe with INTERSECT/EXCEPT.
        intersections: str = ""
        curr_condition: AlbumPropertyKeyValue
        for curr_condition in condition_list:
            if curr_condition.value:
                # positive
                intersections += (f"\nINTERSECT SELECT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} "
                                  f"FROM {TableName.ALBUM_PROPERTY_V1.value} "
                                  f"WHERE {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ? AND "
                                  f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} = ?")
                values.extend([curr_condition.key, curr_condition.value])
            else:
                # negative
                intersections += (f"\nEXCEPT SELECT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} "
                                  f"FROM {TableName.ALBUM_PROPERTY_V1.value} "
                                  f"WHERE {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ?")
                values.append(curr_condition.key)
        # val_freq is computed with a single window pass over the filtered rows.
        # The representative album is picked deterministically (MIN) instead of
        # with a ROW_NUMBER() ... ORDER BY RANDOM() window, which forced a full
        # random sort of every row just to keep one album per key.
        sql = f"""
            WITH FilteredUniverse AS (
                SELECT DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                FROM {TableName.ALBUM_PROPERTY_V1.value}
                {intersections}
            ),
            UniverseStats AS (
                SELECT COUNT(*) as total_count FROM FilteredUniverse
            ),
            RankedMetadata AS (
                SELECT
                    apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} as p_key,
                    apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} as p_value,
                    apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value} as p_id,
                    COUNT(*) OVER(
                        PARTITION BY apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
                                     apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
                    ) as val_freq
                FROM
                    {TableName.ALBUM_PROPERTY_V1.value} apv
                JOIN
                    FilteredUniverse fu ON apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value} = fu.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                {key_filter}
            )
            SELECT
                p_key,
                COUNT(DISTINCT p_value) AS unique_value_count,
                CASE
                    WHEN COUNT(DISTINCT p_id) < (SELECT total_count FROM UniverseStats) THEN 1
                    ELSE 0
                END AS is_missing_for_some,
                MIN(p_id) AS representative_album_id,
                COUNT(*) AS row_count
            FROM RankedMetadata
            GROUP BY p_key
            HAVING
                -- 1. Basics: Not a single-value constant
                (unique_value_count > 1 OR is_missing_for_some = 1)
                -- 2. Basics: Not a unique ID
                --AND unique_value_count < (SELECT total_count FROM UniverseStats)
                AND MAX(val_freq) >= 1
                -- 3. Hide only if ALL values span the entire result set (min_freq == total)
                AND MIN(val_freq) < (SELECT total_count FROM UniverseStats)
            ORDER BY p_key;
        """
    # key_filter appears twice in the unfiltered query (KeyStats and the
    # KeyValueStats sub-query) and once in the filtered one.
    final_values: tuple[str, ...] = (tuple(key_values + key_values) if not condition_list
                                     else tuple(values + key_values))
    the_connection: sqlite3.Connection = get_working_connection(connection)
    try:
        rows = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=tuple(final_values))
        res: list[AlbumPropertyKeyOccurrence] = []
        row_counts: dict[str, int] = {}
        for row in rows if rows else []:
            res.append(AlbumPropertyKeyOccurrence(
                property_key=row[0],
                property_value_count=row[1],
                is_missing_for_some=row[2],
                representative_album_id=row[3]))
            row_counts[row[0]] = row[4]
        # MIN(album_id) returns the same first album for every key, so all keys
        # would show the same cover art. Replace it with a per-key offset lookup,
        # which is much cheaper than sorting every row with ORDER BY RANDOM().
        for idx, curr_occ in enumerate(res):
            representative_album_id: str | None = __get_representative_album_id_by_offset(
                property_key=curr_occ.property_key,
                row_count=row_counts.get(curr_occ.property_key, 0),
                condition_list=condition_list,
                connection=the_connection)
            if representative_album_id is not None:
                res[idx] = curr_occ._replace(representative_album_id=representative_album_id)
        return res
    finally:
        # Use a finally block to ensure closure if we opened it locally
        if connection is None:
            the_connection.close()


def get_album_property_value_occurence_list(
        condition_list: list[AlbumPropertyKeyValue],
        property_key: str,
        connection: sqlite3.Connection | None = None) -> list[AlbumPropertyValueOccurrence]:
    values: list[str] = []
    intersections: str = ""
    curr_condition: AlbumPropertyKeyValue
    for curr_condition in condition_list if condition_list else []:
        # positive or negative?
        if curr_condition.value:
            # positive
            intersections += __create_album_property_intersect()
            values.append(curr_condition.key)
            values.append(curr_condition.value)
        else:
            # negative
            intersections += __create_album_property_except()
            values.append(curr_condition.key)
    # property_key appears twice
    values.extend([property_key] * 2)
    sql: str = f"""
        WITH FilteredUniverse AS (
            -- Your active filters (Genre=Classical, etc.)
            SELECT
                DISTINCT {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
            FROM
                {TableName.ALBUM_PROPERTY_V1.value}
            {intersections}
        ),
        KeyStats AS (
            -- Check once if this specific key is missing from any albums in our universe
            SELECT
                CASE
                    WHEN COUNT(DISTINCT fu.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) >
                            COUNT(DISTINCT apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) THEN 1
                    ELSE 0
                END as has_missing
            FROM FilteredUniverse fu
            LEFT JOIN
                {TableName.ALBUM_PROPERTY_V1.value} apv
            ON
                fu.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value} =
                    apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                AND apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ?
        )
        SELECT
            apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value},
            COUNT(apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) AS album_count,
            -- Jackpot: A representative ID for THIS SPECIFIC value (e.g., a sample for '1994')
            MIN(apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}) AS representative_album_id,
            -- Carry the missing flag through
            (SELECT has_missing FROM KeyStats) AS key_is_missing_somewhere
        FROM
            {TableName.ALBUM_PROPERTY_V1.value} apv
        JOIN
            FilteredUniverse fu ON
                apv.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value} = fu.{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
        WHERE
            apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ?
        GROUP BY
            apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
        ORDER BY
            apv.{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} ASC
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=tuple(values))
    res: list[AlbumPropertyValueOccurrence] = []
    for row in rows if rows else []:
        res.append(AlbumPropertyValueOccurrence(
            property_value=row[0],
            album_count=row[1],
            representative_album_id=row[2],
            is_missing_for_some=row[3]))
    if connection is None:
        the_connection.close()
    return res


def get_duplicate_albums(
        offset: int,
        limit: int,
        use_version: bool = False,
        connection: sqlite3.Connection | None = None) -> list[DuplicateAlbumInfo]:
    column_list: list[str] = [
        "COUNT(*) AS occurrence_count",
        f"MAX({AlbumMetadataModel.ALBUM_COVER_ART.column_name.value}) AS album_cover_art",
        f"{AlbumMetadataModel.ALBUM_ARTIST.column_name.value} AS album_artist",
        f"{AlbumMetadataModel.ALBUM_NAME.column_name.value} AS album_name"]
    where_conditions: list[str] = [
        "album_artist IS NOT NULL",
        "album_name IS NOT NULL"]
    group_by_columns: list[str] = [
        "album_artist",
        "album_name"]
    order_by_columns: list[str] = [
        "occurrence_count DESC",
        "album_artist",
        "album_name"]
    if use_version:
        column_list.append(f"COALESCE(NULLIF(TRIM({AlbumMetadataModel.ALBUM_VERSION.column_name.value}), ''), 'None') AS album_version")
        where_conditions.append("album_version IS NOT NULL")
        group_by_columns.append("album_version")
        order_by_columns.append("album_version")
    parameters: tuple[int, int] = (limit, offset)
    sql: str = f"""
        SELECT
            {', '.join(column_list)}
        FROM
            {TableName.ALBUM_METADATA_V1.value}
        WHERE
            {" AND ".join(where_conditions)}
        GROUP BY
            {', '.join(group_by_columns)}
        HAVING
            COUNT(*) >= 2
        ORDER BY
            {', '.join(order_by_columns)}
        LIMIT ? OFFSET ?
    """
    # msgproc.log(f"get_duplicate_albums sql [{sql}] parameters [{parameters}]")
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=parameters)
    duplicate_albums: list[DuplicateAlbumInfo] = []
    for row in rows if rows else []:
        # msgproc.log(f"get_duplicate_albums row [{row}]")
        duplicate_albums.append(DuplicateAlbumInfo(
            occurrence_count=row[0],
            album_cover_art=row[1],
            album_artist=row[2],
            album_name=row[3],
            album_version=row[4] if use_version else None))
    if connection is None:
        the_connection.close()
    return duplicate_albums


def get_other_albums_by_name(
        artist_id: str,
        album_name: str,
        other_than_album_id: str,
        connection: sqlite3.Connection | None = None) -> list[DuplicateAlbumOccurrence]:
    param_list: list[str] = [artist_id, album_name, other_than_album_id]
    where_conditions: list[str] = [
        f"{AlbumMetadataModel.ALBUM_ARTIST_ID.column_name.value} = ?",
        f"UPPER({AlbumMetadataModel.ALBUM_NAME.column_name.value}) = UPPER(?)",
        f"{AlbumMetadataModel.ALBUM_ID.column_name.value} != ?"]
    parameters: tuple = tuple(param_list)
    sql: str = f"""
        SELECT
            {AlbumMetadataModel.ALBUM_ID.column_name.value},
            {AlbumMetadataModel.ALBUM_ARTIST.column_name.value},
            {AlbumMetadataModel.ALBUM_DISPLAY_ARTIST.column_name.value},
            {AlbumMetadataModel.ALBUM_NAME.column_name.value},
            {AlbumMetadataModel.ALBUM_VERSION.column_name.value},
            {AlbumMetadataModel.ALBUM_COVER_ART.column_name.value},
            {AlbumMetadataModel.ALBUM_LOSSLESS_STATUS.column_name.value},
            {AlbumMetadataModel.QUALITY_BADGE.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_YEAR.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_MONTH.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_DAY.column_name.value}
        FROM
            {TableName.ALBUM_METADATA_V1.value}
        WHERE
            {" AND ".join(where_conditions)}
        ORDER BY
            {AlbumMetadataModel.ALBUM_ID.column_name.value}
    """
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=parameters)
    duplicate_albums: list[DuplicateAlbumOccurrence] = []
    for row in rows if rows else []:
        # msgproc.log(f"get_duplicate_album_occurrences row [{row}]")
        duplicate_albums.append(DuplicateAlbumOccurrence(
            album_id=row[0],
            album_artist=row[1],
            album_display_artist=row[2],
            album_name=row[3],
            album_version=row[4],
            album_cover_art=row[5],
            lossless_status=row[6],
            quality_badge=row[7],
            album_release_date_year=row[8],
            album_release_date_month=row[9],
            album_release_date_day=row[10]))
    if connection is None:
        the_connection.close()
    return duplicate_albums


def get_duplicate_album_occurrences(
        album_artist: str,
        album_name: str,
        album_version: str | None = None,
        connection: sqlite3.Connection | None = None) -> list[DuplicateAlbumOccurrence]:
    param_list: list[str] = [album_artist, album_name]
    where_conditions: list[str] = [
        f"{AlbumMetadataModel.ALBUM_ARTIST.column_name.value} = ?",
        f"{AlbumMetadataModel.ALBUM_NAME.column_name.value} = ?"]
    if album_version is not None:
        param_list.append(album_version)
        where_conditions.append(f"{AlbumMetadataModel.ALBUM_VERSION.column_name.value} = ?")
    parameters: tuple = tuple(param_list)
    sql: str = f"""
        SELECT
            {AlbumMetadataModel.ALBUM_ID.column_name.value},
            {AlbumMetadataModel.ALBUM_ARTIST.column_name.value},
            {AlbumMetadataModel.ALBUM_DISPLAY_ARTIST.column_name.value},
            {AlbumMetadataModel.ALBUM_NAME.column_name.value},
            {AlbumMetadataModel.ALBUM_VERSION.column_name.value},
            {AlbumMetadataModel.ALBUM_COVER_ART.column_name.value},
            {AlbumMetadataModel.ALBUM_LOSSLESS_STATUS.column_name.value},
            {AlbumMetadataModel.QUALITY_BADGE.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_YEAR.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_MONTH.column_name.value},
            {AlbumMetadataModel.ALBUM_RELEASE_DATE_DAY.column_name.value}
        FROM
            {TableName.ALBUM_METADATA_V1.value}
        WHERE
            {" AND ".join(where_conditions)}
        ORDER BY
            {AlbumMetadataModel.ALBUM_ID.column_name.value}
    """
    # msgproc.log(f"get_duplicate_album_occurrences sql [{sql}] parameters [{parameters}]")
    the_connection: sqlite3.Connection = get_working_connection(connection)
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(sql=sql, parameters=parameters)
    duplicate_albums: list[DuplicateAlbumOccurrence] = []
    for row in rows if rows else []:
        # msgproc.log(f"get_duplicate_album_occurrences row [{row}]")
        duplicate_albums.append(DuplicateAlbumOccurrence(
            album_id=row[0],
            album_artist=row[1],
            album_display_artist=row[2],
            album_name=row[3],
            album_version=row[4],
            album_cover_art=row[5],
            lossless_status=row[6],
            quality_badge=row[7],
            album_release_date_year=row[8],
            album_release_date_month=row[9],
            album_release_date_day=row[10]))
    if connection is None:
        the_connection.close()
    return duplicate_albums


def get_album_property_values(
        condition_list: list[AlbumPropertyKeyValue] | None = None,
        connection: sqlite3.Connection | None = None) -> list[AlbumPropertyValueSelection]:
    # msgproc.log(f"get_album_property_values condition count [{len(condition_list) if condition_list else 0}]")
    sql_initial: str = f"""
        SELECT
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value},
            count(*)
        FROM
            {TableName.ALBUM_PROPERTY_V1.value}
    """
    sql_intermediate: str
    if condition_list and len(condition_list) > 0:
        where_condition: str = (f"({AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} = ? AND "
                                f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value} = ?)")
        where: str = " OR ".join([where_condition] * len(condition_list))
        sql_intermediate = f"""
            WHERE {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} in (
                SELECT
                    {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                FROM
                    {TableName.ALBUM_PROPERTY_V1.value}
                WHERE
                    {where}
                GROUP BY
                    {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}
                HAVING
                    COUNT(DISTINCT {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}) = {len(condition_list)})
        """
    else:
        sql_intermediate = ""
    sql_final: str = f"""
        GROUP BY
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
        ORDER BY
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value},
            {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}
    """
    sql: str = sql_initial + sql_intermediate + sql_final
    parameters: list[str | None] = []
    curr: AlbumPropertyKeyValue
    for curr in condition_list if condition_list else []:
        parameters.extend([curr.key, curr.value])
    the_connection: sqlite3.Connection = get_working_connection(connection)
    result: list[AlbumPropertyValueSelection] = []
    rows: list[Any] = __get_sqlite3_selector(connection=the_connection)(
        sql=sql,
        parameters=tuple(parameters))
    for row in rows if rows else []:
        key: str = row[0]
        value: str = row[1]
        album_count: int = row[2]
        result.append(AlbumPropertyValueSelection(
            album_property_key=key,
            album_property_value=value,
            album_count=album_count))
    if connection is None:
        the_connection.close()
    return result


def purge_spurious_caches():
    msgproc.log("purge_spurious_caches starting ...")
    cache_not_in: list[str] = [c.cache_name for c in CacheType]
    qmark_list: str = __create_qmark_list(len(cache_not_in))
    sql: str = f"""
        DELETE FROM {TableName.KV_CACHE_V1.name}
        WHERE {KeyValueCacheColumnName.ITEM_PARTITION.value} NOT IN ({qmark_list})
    """
    t = tuple(cache_not_in)
    upd_count: int = __execute_update(
        sql=sql,
        data=t)
    msgproc.log(f"purge_spurious_caches deleted [{upd_count}] entries")


def purge_id_cache():
    msgproc.log("purge_id_cache starting ...")
    sql: str = f"""
        DELETE FROM {TableName.KV_CACHE_V1.name}
        WHERE {KeyValueCacheColumnName.ITEM_PARTITION.value} = ?
    """
    t = (CacheType.ITEM_IDENTIFIER_CODEC.cache_name,)
    upd_count: int = __execute_update(
        sql=sql,
        data=t)
    msgproc.log(f"purge_id_cache deleted [{upd_count}] entries")


def _insert_key_value_item(
        key_value_item: KeyValueItem,
        creation_timestamp: datetime.datetime,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> None:
    the_connection: sqlite3.Connection = get_working_connection(connection)
    insert_kv_item_v1(
        sql_executor=__get_sqlite3_executor(the_connection),
        key_value_item=key_value_item,
        creation_timestamp=creation_timestamp,
        do_commit=do_commit if connection else True)
    if connection is None:
        the_connection.close()


def __execute_update(
        sql: str,
        data: tuple,
        connection: sqlite3.Connection | None = None,
        do_commit: bool = True) -> int:
    the_connection: sqlite3.Connection = connection if connection is not None else __get_connection()
    update_count: int = sqlhelper.neutral_execute_update(
        sql_executor=sqlite3util.get_sqlite3_executor(the_connection),
        sql=sql,
        data=data,
        do_commit=do_commit if connection is not None else True)
    if connection is None:
        the_connection.close()
    return update_count


def lock_immediate(connection: sqlite3.Connection):
    connection.execute("BEGIN IMMEDIATE")


def rollback(connection: sqlite3.Connection):
    connection.rollback()


def commit(connection: sqlite3.Connection):
    connection.commit()


def do_vacuum():
    msgproc.log("Executing VACUUM ...")
    connection: sqlite3.Connection = __get_connection()
    cursor_obj = connection.cursor()
    cursor_obj.execute("VACUUM")
    cursor_obj.close()
    connection.close()
    msgproc.log("VACCUM executed.")


def __do_delete_table(table_name: str):
    msgproc.log(f"Deleting table {table_name} ...")
    connection: sqlite3.Connection = __get_connection()
    cursor_obj = connection.cursor()
    cursor_obj.execute(f"DROP TABLE {table_name}")
    cursor_obj.close()
    connection.close()
    msgproc.log(f"Deleted table {table_name}.")


def __do_create_table(table_name: str, sql: str):
    msgproc.log(f"Preparing table {table_name} ...")
    connection: sqlite3.Connection = __get_connection()
    cursor_obj = connection.cursor()
    cursor_obj.execute(sql)
    cursor_obj.close()
    connection.close()
    msgproc.log(f"Prepared table {table_name}.")


def __do_drop_index(index_name: str):
    msgproc.log(f"Dropping index {index_name} ...")
    connection: sqlite3.Connection = __get_connection()
    cursor_obj = connection.cursor()
    cursor_obj.execute(f"DROP INDEX IF EXISTS {index_name}")
    cursor_obj.close()
    connection.close()
    msgproc.log(f"Dropped index {index_name}.")


def __get_db_filename() -> str:
    return f"{constants.PluginConstant.PLUGIN_NAME.value}.db"


def __get_db_full_path() -> str:
    return os.path.join(
        upmplgutils.getcachedir(constants.PluginConstant.PLUGIN_NAME.value),
        __get_db_filename())

# try to read timeout once
# as db connection is created continuously
_database_timeout_seconds: int = config.get_config_param_as_int(constants.ConfigParam.DATABASE_TIMEOUT)
_database_busy_timeout_seconds: int = config.get_config_param_as_int(constants.ConfigParam.DATABASE_BUSY_TIMEOUT)


def __get_connection(timeout_seconds: float = 5.0) -> sqlite3.Connection:
    try:
        sqlite3.register_converter("TIMESTAMP", __adapt_flexible_timestamp)
        # Use the configurable timeout parameter
        connection = sqlite3.connect(
            __get_db_full_path(),
            timeout=float(_database_timeout_seconds),
            detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES
        )
        connection.execute("PRAGMA foreign_keys = ON;")
        connection.execute("PRAGMA journal_mode=WAL;")
        # apply busy timeout here as well
        connection.execute(f"PRAGMA busy_timeout = {_database_busy_timeout_seconds * 1_000};")
        connection.create_function("simplify", 1, simplify)
        return connection
    except sqlite3.OperationalError as e:
        if "database is locked" in str(e):
            msgproc.log("Database is locked")
        raise # Re-raise


def __prepare_table_db_version():
    # Creating table
    create_table: str = f"""
        CREATE TABLE IF NOT EXISTS {TableName.DB_VERSION.value}(
        version VARCHAR(32) PRIMARY KEY)
    """
    connection: sqlite3.Connection = __get_connection()
    cursor_obj = connection.cursor()
    cursor_obj.execute(create_table)
    cursor_obj.close()
    connection.close()


def get_db_version() -> str | None:
    connection: sqlite3.Connection = __get_connection()
    cursor = connection.cursor()
    cursor.execute(sqlhelper.create_simple_select_sql(
        table_name=TableName.DB_VERSION.value,
        select_column_list=["version"]))
    rows = cursor.fetchall()
    cursor.close()
    connection.close()
    if rows:
        return rows[0][0]
    return None


def __store_db_version(version: str):
    db_version: str | None = get_db_version()
    connection: sqlite3.Connection
    if not db_version:
        msgproc.log(f"Setting db version to [{version}] ...")
        insert_tuple = (version,)
        connection = __get_connection()
        cursor = connection.cursor()
        insert_sql: str = sqlhelper.create_simple_insert_sql(
            table_name=TableName.DB_VERSION.value,
            column_list=["version"])
        cursor.execute(insert_sql, insert_tuple)
        cursor.close()
        connection.commit()
        connection.close()
    else:
        msgproc.log(f"Updating db version to [{version}] from [{db_version}] ...")
        update_tuple = (version, db_version)
        connection = __get_connection()
        cursor = connection.cursor()
        update_sql: str = sqlhelper.create_simple_update_sql(
            table_name=TableName.DB_VERSION.value,
            set_column_list=["version"],
            where_column_list=["version"])
        cursor.execute(update_sql, update_tuple)
        cursor.close()
        connection.commit()
        connection.close()
    msgproc.log(f"Db version correctly set to [{version}]")


def do_migration_78():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_METADATA_V1,
            column_name=SongMetadataModel.SONG_DIRECTORY.column_name,
            column_type="TEXT"))


def do_migration_79():
    for table_name in [
            TableName.ALBUM_RECORD_LABEL_V1.value,
            TableName.ALBUM_GENRE_V1.value,
            TableName.ALBUM_MOOD_V1.value,
            TableName.ALBUM_RELEASE_TYPE_V1.value]:
        __do_create_table(
            table_name=table_name,
            sql=create_index_on_columns(
                table_name=table_name,
                index_name=f"{table_name}_{ColumnName.ALBUM_ID.value}_index",
                column_name_list=[ColumnName.ALBUM_ID]))


def do_migration_77():
    # Replace the (key, value) index with a covering (key, value, album_id) one.
    # The old index does not contain album_id, so queries that scan it in
    # (key, value) order and then need album_id (e.g.
    # get_album_property_key_occurence_list) fall back to a table lookup per row.
    # The new index shares the same prefix, making the old one redundant, so it
    # is dropped.
    __do_create_table(
        table_name=TableName.ALBUM_PROPERTY_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_PROPERTY_V1.value,
            index_name=(f"{TableName.ALBUM_PROPERTY_V1.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}"),
            column_name_list=[
                AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name,
                AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name,
                AlbumPropertyMetaModel.ALBUM_ID.column_name]))
    __do_drop_index(
        index_name=(f"idx_{TableName.ALBUM_PROPERTY_V1.value}_"
                    f"{TableName.ALBUM_PROPERTY_V1.value}_"
                    f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value}_"
                    f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}"))


def do_migration_76():
    purge_id_cache()


def do_migration_75():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_GROUPING.column_name,
            column_type="TEXT"))


def do_migration_74():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_COMMENT.column_name,
            column_type="TEXT"))


def do_migration_73():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_ARTIST_MB_ID.column_name,
            column_type="TEXT"))


def do_migration_72():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_REPLAY_GAIN.column_name,
            column_type="FLOAT"))


def do_migration_71():
    sql: str = f"""
        UPDATE {TableName.ARTIST_METADATA_V1.value}
        SET {ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value} = {ArtistMetadataModel.ARTIST_NAME.column_name.value}
        WHERE {ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value} IS null
    """
    __execute_update(
        sql=sql,
        data=())


def do_migration_70():
    __do_create_table(
        table_name=TableName.ALBUM_PROPERTY_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_PROPERTY_V1.value,
            index_name=(f"{TableName.ALBUM_PROPERTY_V1.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}"),
            column_name_list=[
                AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name,
                AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name]))


def do_migration_69():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ArtistMetadataModel.ARTIST_STARRED.column_name,
            column_type="TIMESTAMP"))


def do_migration_68():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_STARRED.column_name,
            column_type="TIMESTAMP"))


def do_migration_67():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_METADATA_V1,
            column_name=SongMetadataModel.SONG_STARRED.column_name,
            column_type="TIMESTAMP"))


def do_migration_66():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_MEDIA_TYPE.column_name,
            column_type="VARCHAR(255)"))


def do_migration_65():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_DISC_COUNT.column_name,
            column_type="INTEGER"))


def do_migration_64():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_RELEASE_TYPE_LIST.column_name,
            column_type="TEXT"))


def do_migration_63():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_RECORD_LABEL_LIST.column_name,
            column_type="TEXT"))


def do_migration_62():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_MOOD_LIST.column_name,
            column_type="TEXT"))


def do_migration_61():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_GENRE_LIST.column_name,
            column_type="TEXT"))


def do_migration_60():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_RELEASE_DATE_STR.column_name,
            column_type="VARCHAR(255)"))


def do_migration_59():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_ORIGINAL_RELEASE_DATE_STR.column_name,
            column_type="VARCHAR(255)"))


def do_migration_58():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_LOSSLESS_STATUS.column_name,
            column_type="VARCHAR(255)"))


def do_migration_57():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=AlbumMetadataModel.ALBUM_AVERAGE_BITRATE.column_name,
            column_type="INTEGER"))


def do_migration_56():
    __do_create_table(
        table_name=TableName.ALBUM_PROPERTY_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_PROPERTY_V1.value,
            index_name=(f"{TableName.ALBUM_PROPERTY_V1.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_ID.column_name.value}_"
                        f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value}"),
            column_name_list=[AlbumPropertyMetaModel.ALBUM_ID.column_name, AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name]))


def do_migration_55():
    __do_create_table(
        table_name=TableName.ALBUM_PROPERTY_V1.value,
        sql=__get_sql_create_table_album_property_v1())


def do_migration_54():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_METADATA_V1,
            column_name=SongMetadataModel.SONG_LOSSLESS_STATUS.column_name,
            column_type="VARCHAR(255)"))


def do_migration_53():
    __do_delete_table(table_name=DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value)


def do_migration_52():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_METADATA_V1.value,
            index_name=f"{TableName.ALBUM_METADATA_V1.value}_{AlbumMetadataModel.ALBUM_ARTIST_ID.column_name.value}_index",
            column_name_list=[AlbumMetadataModel.ALBUM_ARTIST_ID.column_name]))


def do_migration_51():
    __do_create_table(
        table_name=TableName.SONG_CONTRIBUTOR_V1.value,
        sql=__get_sql_create_table_song_contributor_v1())


def do_migration_50():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.SONG_METADATA_V1.value,
            index_name=f"{TableName.SONG_METADATA_V1.value}_{SongMetadataModel.SONG_COVER_ART.column_name.value}_index",
            column_name_list=[SongMetadataModel.SONG_COVER_ART.column_name]))


def do_migration_49():
    __do_create_table(
        table_name=TableName.SONG_ARTIST_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_ARTIST_V1,
            column_name=SongArtistMetaModel.SONG_ALBUM_ID.column_name,
            column_type="VARCHAR(255)"))


def do_migration_48():
    __do_create_table(
        table_name=TableName.SONG_ALBUM_ARTIST_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_ALBUM_ARTIST_V1,
            column_name=SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name,
            column_type="VARCHAR(255)"))


def do_migration_47():
    __do_create_table(
        table_name=TableName.SONG_ARTIST_V1.value,
        sql=__get_sql_create_table_song_artist_v1())


def do_migration_46():
    __do_create_table(
        table_name=TableName.SONG_ALBUM_ARTIST_V1.value,
        sql=__get_sql_create_table_song_album_artist_v1())


def do_migration_45():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ARTIST_METADATA_V1.value,
            index_name=f"{TableName.ARTIST_METADATA_V1.value}_{ArtistMetadataModel.ARTIST_COVER_ART.column_name.value}_index",
            column_name_list=[ArtistMetadataModel.ARTIST_COVER_ART.column_name]))


def do_migration_44():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_METADATA_V1.value,
            index_name=f"{TableName.ALBUM_METADATA_V1.value}_{ColumnName.ALBUM_COVER_ART.value}_index",
            column_name_list=[ColumnName.ALBUM_COVER_ART]))


def do_migration_43():
    __do_create_table(
        table_name=DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value,
        sql=create_index_on_columns(
            table_name=DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value,
            index_name="album_cover_art_by_artist_v1_album_cover_art_index",
            column_name_list=[ColumnName.ALBUM_COVER_ART]))


def do_migration_42():
    # msgproc.log(__get_sql_create_table_album_art_by_artist_v1())
    __do_create_table(
        table_name=DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value,
        sql=__get_sql_create_table_album_art_by_artist_v1())


def do_migration_41():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_METADATA_V1,
            column_name=ColumnName.SONG_DISPLAY_COMPOSER,
            column_type="TEXT"))
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.SONG_METADATA_V1,
            column_name=ColumnName.SONG_SORT_NAME,
            column_type="TEXT"))


def do_migration_40():
    __do_create_table(
        table_name=TableName.SONG_METADATA_V1.value,
        sql=__get_sql_create_table_song_metadata_v1())


def do_migration_39():
    __do_create_table(
        table_name=TableName.ALBUM_RELEASE_TYPE_V1.value,
        sql=__get_sql_create_table_album_release_type_v1())


def do_migration_38():
    __do_create_table(
        table_name=TableName.ALBUM_MOOD_V1.value,
        sql=__get_sql_create_table_album_mood_v1())


def do_migration_37():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_TRACK_QUALITY_SUMMARY,
            column_type="VARCHAR(255)"))


def do_migration_36():
    __do_create_table(
        table_name=TableName.ALBUM_RECORD_LABEL_V1.value,
        sql=__get_sql_create_table_album_record_label_v1())


def do_migration_35():
    __do_create_table(
        table_name=TableName.ALBUM_GENRE_V1.value,
        sql=__get_sql_create_table_album_genre_v1())


def do_migration_34():
    __do_create_table(
        table_name=TableName.ALBUM_ARTIST_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_ARTIST_V1,
            column_name=ColumnName.CREATED_TIMESTAMP,
            column_type="TIMESTAMP"))
    __do_create_table(
        table_name=TableName.ALBUM_DISC_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_DISC_V1,
            column_name=ColumnName.CREATED_TIMESTAMP,
            column_type="TIMESTAMP"))


def do_migration_33():
    __do_create_table(
        table_name=TableName.ALBUM_ARTIST_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_ARTIST_V1.value,
            index_name="album_artist_artist_occurrence_index",
            column_name_list=[ColumnName.ALBUM_ID, ColumnName.ARTIST_ID]))
    __do_create_table(
        table_name=TableName.ALBUM_DISC_V1.value,
        sql=create_index_on_columns(
            table_name=TableName.ALBUM_DISC_V1.value,
            index_name="album_disc_index_index",
            column_name_list=[ColumnName.ALBUM_ID, ColumnName.DISC_NUM]))


def do_migration_32():
    __do_create_table(
        table_name=TableName.ALBUM_DISC_V1.value,
        sql=__sql_create_table_album_disc_v1)


def do_migration_31():
    __do_create_table(
        table_name=TableName.ALBUM_ARTIST_V1.value,
        sql=__sql_create_table_album_artist_v1)


def do_migration_30():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_ORIGINAL_RELEASE_DATE_YEAR,
            column_type="INTEGER"))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_ORIGINAL_RELEASE_DATE_MONTH,
            column_type="INTEGER"))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_ORIGINAL_RELEASE_DATE_DAY,
            column_type="INTEGER"))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_RELEASE_DATE_YEAR,
            column_type="INTEGER"))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_RELEASE_DATE_MONTH,
            column_type="INTEGER"))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_RELEASE_DATE_DAY,
            column_type="INTEGER"))


def do_migration_29():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_VERSION,
            column_type="VARCHAR(255)"))


def do_migration_28():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_SORT_NAME,
            column_type="VARCHAR(255)"))


def do_migration_27():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_PLAYED,
            column_type="TIMESTAMP"))


def do_migration_26():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_PLAY_COUNT,
            column_type="INTEGER"))


def do_migration_25():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_IS_COMPILATION,
            column_type="INTEGER"))


def do_migration_24():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.EXPLICIT_STATUS,
            column_type="VARCHAR(64)"))


def do_migration_23():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_DISPLAY_ARTIST,
            column_type="VARCHAR(255)"))


def do_migration_22():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_USER_RATING,
            column_type="INTEGER"))


def do_migration_21():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_GENRE,
            column_type="VARCHAR(255)"))


def do_migration_20():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_YEAR,
            column_type="INTEGER"))


def do_migration_19():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_CREATED,
            column_type="TIMESTAMP"))


def do_migration_18():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_DURATION,
            column_type="INTEGER"))


def do_migration_17():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_SONG_COUNT,
            column_type="INTEGER"))


def do_migration_16():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_NAME,
            column_type="VARCHAR(255)"))


def do_migration_15():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_COVER_ART,
            column_type="VARCHAR(255)"))


def do_migration_14():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_ARTIST,
            column_type="VARCHAR(255)"))


def do_migration_13():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=create_index_on_single_column(
            table_name=TableName.ARTIST_METADATA_V1.value,
            column_name=ColumnName.UPDATED_TIMESTAMP.value))
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=create_index_on_single_column(
            table_name=TableName.ALBUM_METADATA_V1.value,
            column_name=ColumnName.UPDATED_TIMESTAMP.value))


def do_migration_12():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ColumnName.ARTIST_SORT_NAME,
            column_type="VARCHAR(255)"))


def do_migration_11():
    __do_create_table(
        table_name=TableName.ARTIST_ROLE_V1.value,
        sql=__sql_create_table_artist_role_v1)


def do_migration_10():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ColumnName.ARTIST_MEDIA_TYPE,
            column_type="VARCHAR(255)"))


def do_migration_9():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_PATH,
            column_type=f"VARCHAR({constants.MaxLength.ALBUM_PATH.value})"))


def do_migration_8():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ColumnName.ARTIST_COVER_ART,
            column_type="VARCHAR(255)"))


def do_migration_7():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ColumnName.ARTIST_ALBUM_COUNT,
            column_type="INTEGER"))


def do_migration_6():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_ARTIST_ID,
            column_type="VARCHAR(255)"))


def do_migration_5():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ALBUM_METADATA_V1,
            column_name=ColumnName.ALBUM_MB_ID,
            column_type="VARCHAR(255)"))


def do_migration_4():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__get_sql_alter_table_add_column(
            table_name=TableName.ARTIST_METADATA_V1,
            column_name=ColumnName.ARTIST_MB_ID,
            column_type="VARCHAR(255)"))


def do_migration_3():
    __do_create_table(
        table_name=TableName.ARTIST_METADATA_V1.value,
        sql=__sql_create_table_artist_metadata_v1)


def do_migration_2():
    __do_create_table(
        table_name=KeyValueTableName.TABLE_NAME_V1.table_name,
        sql=build_create_cache_v1_sql())


def do_migration_1():
    __do_create_table(
        table_name=TableName.ALBUM_METADATA_V1.value,
        sql=__sql_create_table_album_metadata_v1)


def migration_24():
    migration_template("25", do_migration_24)


def migration_23():
    migration_template("24", do_migration_23)


def migration_22():
    migration_template("23", do_migration_22)


def migration_21():
    migration_template("22", do_migration_21)


def migration_20():
    migration_template("21", do_migration_20)


def migration_19():
    migration_template("20", do_migration_19)


def migration_18():
    migration_template("19", do_migration_18)


def migration_17():
    migration_template("18", do_migration_17)


def migration_16():
    migration_template("17", do_migration_16)


def migration_15():
    migration_template("16", do_migration_15)


def migration_14():
    migration_template("15", do_migration_14)


def migration_13():
    migration_template("14", do_migration_13)


def migration_12():
    migration_template("13", do_migration_12)


def migration_11():
    migration_template("12", do_migration_11)


def migration_10():
    migration_template("11", do_migration_10)


def migration_9():
    migration_template("10", do_migration_9)


def migration_8():
    migration_template("9", do_migration_8)


def migration_7():
    migration_template("8", do_migration_7)


def migration_6():
    migration_template("7", do_migration_6)


def migration_5():
    migration_template("6", do_migration_5)


def migration_4():
    migration_template("5", do_migration_4)


def migration_3():
    migration_template("4", do_migration_3)


def migration_2():
    migration_template("3", do_migration_2)


def migration_1():
    migration_template("2", do_migration_1)


def migration_0():
    msgproc.log("Creating db version 1 ...")
    __store_db_version("1")
    msgproc.log("Created db version 1.")


def migration_template(new_version: str, migration_function: Callable):
    msgproc.log(f"Creating db version {new_version} ...")
    migration_function()
    __store_db_version(new_version)
    msgproc.log(f"Updated db to version {new_version}.")


class Migration(NamedTuple):
    migration_name: str
    # None is for the initial migration
    apply_on: str | None
    migration_function: Callable[[], Any]


def __create_migration(applies_on: int, migration_name: str, migration_function: Callable[[], None]):
    return Migration(
            migration_name=migration_name,
            apply_on=str(applies_on),
            migration_function=lambda: migration_template(str(applies_on + 1), migration_function))


def __init():
    verbose: bool = config.get_verbose_logging()
    msgproc.log(f"persistence init: database timeout [{_database_timeout_seconds}]")
    __prepare_table_db_version()
    migrations: list[Migration] = [
        Migration(
            migration_name="Initial Creation",
            apply_on=None,
            migration_function=migration_0),
        Migration(
            migration_name=f"Create new table {TableName.ALBUM_METADATA_V1.value}",
            apply_on="1",
            migration_function=migration_1),
        Migration(
            migration_name=f"Create new table {KeyValueTableName.TABLE_NAME_V1.table_name}",
            apply_on="2",
            migration_function=migration_2),
        Migration(
            migration_name=f"Create new table {TableName.ARTIST_METADATA_V1.value}",
            apply_on="3",
            migration_function=migration_3),
        Migration(
            migration_name=f"Altering {TableName.ARTIST_METADATA_V1.value}, adding artist musicbrainz id",
            apply_on="4",
            migration_function=migration_4),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding album musicbrainz id",
            apply_on="5",
            migration_function=migration_5),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding album artist id",
            apply_on="6",
            migration_function=migration_6),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding artist album count",
            apply_on="7",
            migration_function=migration_7),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding artist cover art",
            apply_on="8",
            migration_function=migration_8),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding album path",
            apply_on="9",
            migration_function=migration_9),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding album media type",
            apply_on="10",
            migration_function=migration_10),
        Migration(
            migration_name=f"Creating new table {TableName.ARTIST_ROLE_V1.value}",
            apply_on="11",
            migration_function=migration_11),
        Migration(
            migration_name=f"Altering {TableName.ARTIST_METADATA_V1.value}, adding {ColumnName.ARTIST_SORT_NAME.value}",
            apply_on="12",
            migration_function=migration_12),
        Migration(
            migration_name=f"Altering {TableName.ARTIST_METADATA_V1.value} and {TableName.ALBUM_METADATA_V1.value}, "
                           f"adding indexes on {ColumnName.UPDATED_TIMESTAMP.value}",
            apply_on="13",
            migration_function=migration_13),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_ARTIST.value}",
            apply_on="14",
            migration_function=migration_14),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_COVER_ART.value}",
            apply_on="15",
            migration_function=migration_15),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_NAME.value}",
            apply_on="16",
            migration_function=migration_16),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_SONG_COUNT.value}",
            apply_on="17",
            migration_function=migration_17),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_DURATION.value}",
            apply_on="18",
            migration_function=migration_18),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_CREATED.value}",
            apply_on="19",
            migration_function=migration_19),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_YEAR.value}",
            apply_on="20",
            migration_function=migration_20),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_GENRE.value}",
            apply_on="21",
            migration_function=migration_21),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_USER_RATING.value}",
            apply_on="22",
            migration_function=migration_22),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_DISPLAY_ARTIST.value}",
            apply_on="23",
            migration_function=migration_23),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.EXPLICIT_STATUS.value}",
            apply_on="24",
            migration_function=migration_24),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_IS_COMPILATION.value}",
            apply_on="25",
            migration_function=lambda: migration_template("26", do_migration_25)),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_PLAY_COUNT.value}",
            apply_on="26",
            migration_function=lambda: migration_template("27", do_migration_26)),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_PLAYED.value}",
            apply_on="27",
            migration_function=lambda: migration_template("28", do_migration_27)),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_SORT_NAME.value}",
            apply_on="28",
            migration_function=lambda: migration_template("29", do_migration_28)),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_VERSION.value}",
            apply_on="29",
            migration_function=lambda: migration_template("30", do_migration_29)),
        Migration(
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding Original Release Date and Release date columns",
            apply_on="30",
            migration_function=lambda: migration_template("31", do_migration_30)),
        __create_migration(
            applies_on=31,
            migration_name=f"Creating new table {TableName.ALBUM_ARTIST_V1.value}",
            migration_function=do_migration_31),
        __create_migration(
            applies_on=32,
            migration_name=f"Creating new table {TableName.ALBUM_DISC_V1.value}",
            migration_function=do_migration_32),
        __create_migration(
            applies_on=33,
            migration_name=f"Creating indexes on {TableName.ALBUM_ARTIST_V1.value} and {TableName.ALBUM_DISC_V1.value}",
            migration_function=do_migration_33),
        __create_migration(
            applies_on=34,
            migration_name=(f"Adding {ColumnName.CREATED_TIMESTAMP.value} on "
                            f"{TableName.ALBUM_ARTIST_V1.value} and {TableName.ALBUM_DISC_V1.value}"),
            migration_function=do_migration_34),
        __create_migration(
            applies_on=35,
            migration_name=f"Creating new table {TableName.ALBUM_GENRE_V1.value}",
            migration_function=do_migration_35),
        __create_migration(
            applies_on=36,
            migration_name=f"Creating new table {TableName.ALBUM_RECORD_LABEL_V1.value}",
            migration_function=do_migration_36),
        __create_migration(
            applies_on=37,
            migration_name=f"Altering {TableName.ALBUM_METADATA_V1.value}, adding {ColumnName.ALBUM_TRACK_QUALITY_SUMMARY.value}",
            migration_function=do_migration_37),
        __create_migration(
            applies_on=38,
            migration_name=f"Creating new table {TableName.ALBUM_MOOD_V1.value}",
            migration_function=do_migration_38),
        __create_migration(
            applies_on=39,
            migration_name=f"Creating new table {TableName.ALBUM_RELEASE_TYPE_V1.value}",
            migration_function=do_migration_39),
        __create_migration(
            applies_on=40,
            migration_name=f"Creating new table {TableName.SONG_METADATA_V1.value}",
            migration_function=do_migration_40),
        __create_migration(
            applies_on=41,
            migration_name=(f"Altering {TableName.SONG_METADATA_V1.value}, "
                            f"adding {ColumnName.SONG_DISPLAY_COMPOSER.value} and "
                            f"{ColumnName.SONG_SORT_NAME.value}"),
            migration_function=do_migration_41),
        __create_migration(
            applies_on=42,
            migration_name=f"Creating new table {DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value}",
            migration_function=do_migration_42),
        __create_migration(
            applies_on=43,
            migration_name=(f"Creating index for {ColumnName.ALBUM_COVER_ART.value} on "
                            f"{DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value}"),
            migration_function=do_migration_43),
        __create_migration(
            applies_on=44,
            migration_name=f"Creating index for {ColumnName.ALBUM_COVER_ART.value} on {TableName.ALBUM_METADATA_V1.value}",
            migration_function=do_migration_44),
        __create_migration(
            applies_on=45,
            migration_name=(f"Creating index for {ArtistMetadataModel.ARTIST_COVER_ART.column_name.value} "
                            f"on {TableName.ARTIST_METADATA_V1.value}"),
            migration_function=do_migration_45),
        __create_migration(
            applies_on=46,
            migration_name=f"Creating new table {TableName.SONG_ALBUM_ARTIST_V1.value}",
            migration_function=do_migration_46),
        __create_migration(
            applies_on=47,
            migration_name=f"Creating new table {TableName.SONG_ARTIST_V1.value}",
            migration_function=do_migration_47),
        __create_migration(
            applies_on=48,
            migration_name=(f"Altering table {TableName.SONG_ALBUM_ARTIST_V1.value} "
                            f"adding {SongAlbumArtistMetaModel.SONG_ALBUM_ID.column_name.value}"),
            migration_function=do_migration_48),
        __create_migration(
            applies_on=49,
            migration_name=(f"Altering table {TableName.SONG_ARTIST_V1.value} "
                            f"adding {SongArtistMetaModel.SONG_ALBUM_ID.column_name.value}"),
            migration_function=do_migration_49),
        __create_migration(
            applies_on=50,
            migration_name=(f"Altering table {TableName.SONG_METADATA_V1.value} "
                            f"adding index for {SongMetadataModel.SONG_COVER_ART.column_name.value}"),
            migration_function=do_migration_50),
        __create_migration(
            applies_on=51,
            migration_name=f"Creating new table {TableName.SONG_CONTRIBUTOR_V1.value}",
            migration_function=do_migration_51),
        __create_migration(
            applies_on=52,
            migration_name=(f"Creating index for {AlbumMetadataModel.ALBUM_ARTIST_ID.column_name.value} "
                            f"on {TableName.ALBUM_METADATA_V1.value}"),
            migration_function=do_migration_52),
        __create_migration(
            applies_on=53,
            migration_name=f"Deleting table [{DeletedTableName.ALBUM_COVER_ART_BY_ARTIST_V1.value}]",
            migration_function=do_migration_53),
        __create_migration(
            applies_on=54,
            migration_name=(f"Altering table {TableName.SONG_METADATA_V1.value} "
                            f"adding {SongMetadataModel.SONG_LOSSLESS_STATUS.column_name.value}"),
            migration_function=do_migration_54),
        __create_migration(
            applies_on=55,
            migration_name=f"Creating new table {TableName.ALBUM_PROPERTY_V1.value}",
            migration_function=do_migration_55),
        __create_migration(
            applies_on=56,
            migration_name=(f"Creating index for {AlbumPropertyMetaModel.ALBUM_ID.column_name.value} and "
                            f"{AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} "
                            f"on {TableName.ALBUM_PROPERTY_V1.value}"),
            migration_function=do_migration_56),
        __create_migration(
            applies_on=57,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_AVERAGE_BITRATE.column_name.value}"),
            migration_function=do_migration_57),
        __create_migration(
            applies_on=58,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_LOSSLESS_STATUS.column_name.value}"),
            migration_function=do_migration_58),
        __create_migration(
            applies_on=59,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_ORIGINAL_RELEASE_DATE_STR.column_name.value}"),
            migration_function=do_migration_59),
        __create_migration(
            applies_on=60,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_RELEASE_DATE_STR.column_name.value}"),
            migration_function=do_migration_60),
        __create_migration(
            applies_on=61,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_GENRE_LIST.column_name.value}"),
            migration_function=do_migration_61),
        __create_migration(
            applies_on=62,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_MOOD_LIST.column_name.value}"),
            migration_function=do_migration_62),
        __create_migration(
            applies_on=63,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_RECORD_LABEL_LIST.column_name.value}"),
            migration_function=do_migration_63),
        __create_migration(
            applies_on=64,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_RELEASE_TYPE_LIST.column_name.value}"),
            migration_function=do_migration_64),
        __create_migration(
            applies_on=65,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_DISC_COUNT.column_name.value}"),
            migration_function=do_migration_65),
        __create_migration(
            applies_on=66,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_MEDIA_TYPE.column_name.value}"),
            migration_function=do_migration_66),
        __create_migration(
            applies_on=67,
            migration_name=(f"Altering table {TableName.SONG_METADATA_V1.value} "
                            f"adding {SongMetadataModel.SONG_STARRED.column_name.value}"),
            migration_function=do_migration_67),
        __create_migration(
            applies_on=68,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_STARRED.column_name.value}"),
            migration_function=do_migration_68),
        __create_migration(
            applies_on=69,
            migration_name=(f"Altering table {TableName.ARTIST_METADATA_V1.value} "
                            f"adding {ArtistMetadataModel.ARTIST_STARRED.column_name.value}"),
            migration_function=do_migration_69),
        __create_migration(
            applies_on=70,
            migration_name=(f"Altering table {TableName.ALBUM_PROPERTY_V1.value} "
                            f"adding index for {AlbumPropertyMetaModel.ALBUM_PROPERTY_KEY.column_name.value} "
                            f"and {AlbumPropertyMetaModel.ALBUM_PROPERTY_VALUE.column_name.value}"),
            migration_function=do_migration_70),
        __create_migration(
            applies_on=71,
            migration_name=(f"Updating table {TableName.ARTIST_METADATA_V1.value} "
                            f"setting value for {ArtistMetadataModel.ARTIST_SORT_NAME.column_name.value} "
                            f"to {ArtistMetadataModel.ARTIST_NAME.column_name.value} when empty"),
            migration_function=do_migration_71),
        __create_migration(
            applies_on=72,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_REPLAY_GAIN.column_name.value}"),
            migration_function=do_migration_72),
        __create_migration(
            applies_on=73,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_ARTIST_MB_ID.column_name.value}"),
            migration_function=do_migration_73),
        __create_migration(
            applies_on=74,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_COMMENT.column_name.value}"),
            migration_function=do_migration_74),
        __create_migration(
            applies_on=75,
            migration_name=(f"Altering table {TableName.ALBUM_METADATA_V1.value} "
                            f"adding {AlbumMetadataModel.ALBUM_GROUPING.column_name.value}"),
            migration_function=do_migration_75),
        __create_migration(
            applies_on=76,
            migration_name=("Purge id cache due to changes in ItemIdentifierKey"),
            migration_function=do_migration_76),
        __create_migration(
            applies_on=77,
            migration_name=(f"Making index on {TableName.ALBUM_PROPERTY_V1.value} "
                            f"covering {AlbumPropertyMetaModel.ALBUM_ID.column_name.value}"),
            migration_function=do_migration_77),
        __create_migration(
                applies_on=78,
                migration_name=(f"Altering table {TableName.SONG_METADATA_V1.value} "
                                f"adding {SongMetadataModel.SONG_DIRECTORY.column_name.value}"),
                migration_function=do_migration_78),
        __create_migration(
                applies_on=79,
                migration_name=(f"Creating indexes on {ColumnName.ALBUM_ID.value} for "
                                f"{TableName.ALBUM_RECORD_LABEL_V1.value}, "
                                f"{TableName.ALBUM_GENRE_V1.value}, "
                                f"{TableName.ALBUM_MOOD_V1.value}, "
                                f"{TableName.ALBUM_RELEASE_TYPE_V1.value}"),
                migration_function=do_migration_79)]
    current_migration: Migration
    migration_counter: int
    for migration_counter, current_migration in enumerate(migrations):
        db_version: str | None = get_db_version()
        if verbose:
            msgproc.log(f"Current db version is [{db_version}] -> "
                        f"Examining migration [{current_migration.migration_name}] "
                        f"index [{migration_counter}] ...")
        if not db_version or db_version == current_migration.apply_on:
            msgproc.log(f"Migration [{current_migration.migration_name}] "
                        f"is executing on current db version [{db_version}] ...")
            current_migration.migration_function()
            msgproc.log(f"Migration [{current_migration.migration_name}] executed.")
        else:
            if verbose:
                msgproc.log(f"Migration [{current_migration.migration_name}] skipped.")
    migrated_db_version: str | None = get_db_version()
    msgproc.log(f"Current db version is [{migrated_db_version}]")


__init()
