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

from enum import Enum, auto
from typing import Any, NamedTuple


class PluginConstant(Enum):
    PLUGIN_RELEASE = "0.10.0.rc5"
    PLUGIN_NAME = "subsonic"


class ItemKey(Enum):
    BIT_DEPTH = "bitDepth"
    SAMPLING_RATE = "samplingRate"
    CHANNEL_COUNT = "channelCount"
    MUSICBRAINZ_ID = "musicBrainzId"
    MEDIA_TYPE = "mediaType"
    RELEASE_TYPES = "releaseTypes"
    ALBUM_ARTISTS = "albumArtists"
    ARTISTS = "artists"
    CONTRIBUTORS = "contributors"
    ORIGINAL_RELEASE_DATE = "originalReleaseDate"
    RELEASE_DATE = "releaseDate"
    EXPLICIT_STATUS = "explicitStatus"
    DISC_TITLES = "discTitles"
    COVER_ART = "coverArt"
    VERSION = "version"
    RECORD_LABELS = "recordLabels"
    IS_COMPILATION = "isCompilation"
    ROLES = "roles"
    MOODS = "moods"
    PLAYED = "played"
    DISPLAY_ARTIST = "displayArtist"
    DISPLAY_ALBUM_ARTIST = "displayAlbumArtist"
    ITEM_SIZE = "size"
    SORT_NAME = "sortName"
    SONG_COUNT = "songCount"
    CREATED = "created"
    USER_RATING = "userRating"
    PLAY_COUNT = "playCount"
    GENRES = "genres"
    SONG_COMMENT = "comment"
    SONG_IS_DIR = "isDir"
    SONG_YEAR = "year"
    SONG_TYPE = "type"
    DISPLAY_COMPOSER = "displayComposer"
    STARRED = "starred"
    SONG_REPLAYGAIN = "replayGain"
    GROUPINGS = "groupings"


class DictKey(Enum):
    ID = "id"
    NAME = "name"
    ROLE = "role"
    SUB_ROLE = "subRole"
    ARTIST = "artist"
    DAY = "day"
    MONTH = "month"
    YEAR = "year"
    DISC = "disc"
    TITLE = "title"

class ReplayGainKey(Enum):
    ALBUM_GAIN = "albumGain"
    TRACK_GAIN = "trackGain"


class AlbumEntryType(Enum):
    ALBUM_VIEW = 1,
    ALBUM_CONTAINER = 2


class Defaults(Enum):
    SUBSONIC_API_MAX_RETURN_SIZE = 500  # API Hard Limit
    FALLBACK_TRANSCODE_CODEC = "ogg"


# we should remove the Defaults enumerated and converge to this new enumerated
class _ConfigParamData(NamedTuple):
    key: str
    default_value: Any
    description: str


class MiscConstant(Enum):
    ENABLE_ALBUM_PROPERTY_KEY = "enablealbumpropertykey"


class ConfigParam(Enum):
    ALLOW_GENRE_IN_ALBUM_CONTAINER = _ConfigParamData(
        "allowgenreinalbumcontainer",
        default_value=False,
        description="Show genre in album container")
    ALLOW_GENRE_IN_ALBUM_VIEW = _ConfigParamData(
        "allowgenreinalbumview",
        default_value=False,
        description="Show genre in album view")

    SHOW_EMPTY_FAVORITES = _ConfigParamData(
        "showemptyfavorites",
        default_value=False,
        description="Show the Favorites entry, even when there are none")
    SHOW_EMPTY_PLAYLISTS = _ConfigParamData(
        "showemptyplaylists",
        default_value=False,
        description="Show the Playlists entry, even when there are none")

    SEARCH_RESULT_ALBUM_AS_CONTAINER = _ConfigParamData(
        "searchresultalbumascontainer",
        default_value=False,
        description="Show search results for albums as containers (breaks some control points, but not upplay)")

    ALLOW_APPEND_ARTIST_IN_ALBUM_CONTAINER = _ConfigParamData(
        "allowappendartistinalbumcontainer",
        default_value=True,
        description="Append artist to album container")
    ALLOW_APPEND_ARTIST_IN_ALBUM_VIEW = _ConfigParamData(
        "allowappendartistinalbumview",
        default_value=False,
        description="Append artist to album view")
    ALLOW_APPEND_ARTIST_IN_SEARCH_RES = _ConfigParamData(
        "allowappendartistinsearchresult",
        default_value=False,
        description="Append artist to album search result")

    ARTIST_ALBUM_NEWEST_FIRST = _ConfigParamData(
        "artistalbumnewestfirst",
        default_value=True,
        description="Show albums from the artist from newest to oldest (True) or the opposite (False)")

    ALLOW_QUALITY_BADGE_IN_ALBUM_CONTAINER = _ConfigParamData(
        "allowqbadgeinalbumcontainer",
        default_value=True,
        description="Append quality badge to album container")
    ALLOW_QUALITY_BADGE_IN_ALBUM_VIEW = _ConfigParamData(
        "allowqbadgeinalbumview",
        default_value=False,
        description="Append quality badge to album view")
    ALLOW_QUALITY_BADGE_IN_ALBUM_SEARCH_RES = _ConfigParamData(
        "allowqbadgeinalbumsearchresult",
        default_value=False,
        description="Append quality badge to album search result")

    ALLOW_ALBUM_VERSION_IN_ALBUM_CONTAINER = _ConfigParamData(
        "allowversioninalbumcontainer",
        default_value=True,
        description="Append version to album container")
    ALLOW_ALBUM_VERSION_IN_ALBUM_VIEW = _ConfigParamData(
        "allowversioninalbumview",
        default_value=True,
        description="Append version to album view")
    ALLOW_ALBUM_VERSION_IN_ALBUM_SEARCH_RES = _ConfigParamData(
        "allowversioninalbumsearchresult",
        default_value=True,
        description="Append version to album search result")

    APPEND_YEAR_TO_ALBUM_CONTAINER = _ConfigParamData(
        "appendyeartoalbumcontainer",
        default_value=True,
        description="Show year in album container")
    APPEND_YEAR_TO_ALBUM_VIEW = _ConfigParamData(
        "appendyeartoalbumview",
        default_value=False,
        description="Show year in album view")
    APPEND_YEAR_TO_ALBUM_SEARCH_RES = _ConfigParamData(
        "appendyeartoalbumsearchresult",
        default_value=False,
        description="Show year in album search result")

    PREPEND_NUMBER_IN_ALBUM_LIST = _ConfigParamData(
        "prependnumberinalbumlist",
        default_value=False,
        description="Add number in album lists, mostly to defeat client sorting")

    SHOW_ALBUM_MBID_IN_ALBUM_CONTAINER = _ConfigParamData(
        "showalbummbidinalbumcontainer",
        default_value=False,
        description="Show album musicbrainz id in album container")
    SHOW_ALBUM_MBID_IN_ALBUM_VIEW = _ConfigParamData(
        "showalbummbidinalbumview",
        default_value=False,
        description="Show album musicbrainz id in album view")
    SHOW_ALBUM_MBID_IN_ALBUM_SEARCH_RES = _ConfigParamData(
        "showalbummbidinalbumsearchres",
        default_value=False,
        description="Show album musicbrainz id in album search result")
    # only determines if mb id is shown or we just show "mb" in order to say that there is an album mb id
    SHOW_ALBUM_MB_ID_AS_PLACEHOLDER = _ConfigParamData(
        "showalbummbidasplaceholder",
        default_value=True,
        description="Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for album is enabled")

    SHOW_ARTIST_MB_ID = _ConfigParamData(
        "showartistmbid",
        default_value=False,
        description="Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for artist is enabled")
    # only determines if mb id is shown or we just show "mb" in order to say that there is an artist mb id
    SHOW_ARTIST_MB_ID_AS_PLACEHOLDER = _ConfigParamData(
        "showartistmbidasplaceholder",
        default_value=True,
        description="Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for artist is enabled")

    WHITELIST_CODECS = _ConfigParamData(
        "whitelistcodecs",
        default_value="alac,wav,flac,dsf",
        description=("List of codecs in a whitelist "
                     "because they are considered lossless, comma separated"))

    ALLOW_BLACKLIST_CODEC_IN_SONG = _ConfigParamData(
        "allowblacklistedcodecinsong",
        default_value=True,
        description="Show codecs that do not belong to whitelist in song lists")

    SERVER_SIDE_SCROBBLING = _ConfigParamData(
        "serversidescrobbling",
        default_value=False,
        description="Scrobble to the subsonic server when trackuri is invoked")

    DUMP_ACTION_ON_MB_ALBUM_CACHE = _ConfigParamData(
        "dumpactiononmbalbumcache",
        default_value=False,
        description="Show actions on album cache in logs")

    SET_CLASS_TO_ALBUM_FOR_NAVIGABLE_ALBUM = _ConfigParamData(
        "setclasstoalbumfornavigablealbum",
        default_value=False,
        description="Force the navigable album to have the album class")
    DUMP_ALBUM_SORTABLE_DATE = _ConfigParamData(
        "dumpalbumsortabledate",
        default_value=False,
        description="Show what is used for sorting by date in logs")
    SHOW_ALBUM_PATHS_IN_LOG = _ConfigParamData(
        "showalbumpathsinlog",
        default_value=False,
        description="Show album path in logs")
    SHOW_ARTIST_ID = _ConfigParamData(
        "showartistid",
        default_value=False,
        description="Show artist id in artist")

    SEARCH_LIMIT = _ConfigParamData(
        "searchlimit",
        default_value=50,
        description="Max items to show when searching")
    ARTIST_SEARCH_LIMIT = _ConfigParamData(
        "artistsearchlimit",
        default_value=50,
        description="Max artists to show when searching")
    ALBUM_SEARCH_LIMIT = _ConfigParamData(
        "albumsearchlimit",
        default_value=50,
        description="Max albums to show when searching")
    SONG_SEARCH_LIMIT = _ConfigParamData(
        "songsearchlimit",
        default_value=100,
        description="Max songs to show when searching")

    ITEMS_PER_PAGE = _ConfigParamData(
        "itemsperpage",
        default_value=20,
        description="Items per page")
    MAX_ADDITIONAL_ARTISTS = _ConfigParamData(
        "maxadditionalartists",
        default_value=25,
        description="Max additional artists shown without creating a dedicated entry")
    MAX_ARTISTS_PER_PAGE = _ConfigParamData(
        "maxartistsperpage",
        default_value=20,
        description="Artists per page")
    MAX_ADDITIONAL_ALBUM_ARTISTS_PER_PAGE = _ConfigParamData(
        "maxadditionalalbumartistsperpage",
        default_value=10,
        description="Max number of additional artists per page")
    DUMP_STREAMING_PROPERTIES = _ConfigParamData(
        "dumpstreamingproperties",
        default_value=False,
        description="Dump streaming properties to log")
    APPEND_CODECS_TO_ALBUM = _ConfigParamData(
        "appendcodecstoalbum",
        default_value=False,
        description="Show codec in album")
    APPEND_ROLES_TO_ARTIST = _ConfigParamData(
        "appendrolestoartist",
        default_value=False,
        description="Append roles to artist")
    TRANSCODE_CODEC = _ConfigParamData(
        "transcodecodec",
        default_value="",
        description="Transcode codec to use")
    TRANSCODE_MAX_BITRATE = _ConfigParamData(
        "transcodemaxbitrate",
        default_value="",
        description="Max bitrate to be used when transcoding")
    DISABLE_NAVIGABLE_ALBUM = _ConfigParamData(
        "disablenavigablealbum",
        default_value=False,
        description="Disable navigability for albums")
    DUMP_EXPLICIT_STATUS = _ConfigParamData(
        "dumpexplicitstatus",
        default_value=False,
        description="Dump explicit status to logs")
    ENABLE_IMAGE_CACHING = _ConfigParamData(
        "enableimagecaching",
        default_value=False,
        description="Enables the server to cache images locally")
    SHOW_META_ALBUM_PATH = _ConfigParamData(
        "showmetaalbumpath",
        default_value=False,
        description="Add album paths to upmpd metadata")

    ENABLE_CACHED_IMAGE_AGE_LIMIT = _ConfigParamData(
        "enablecachedimageagelimit",
        default_value=False,
        description="Enables check on age for cached images")
    CACHED_IMAGE_MAX_AGE_DAYS = _ConfigParamData(
        "cachedimagemaxagedays",
        default_value=60,
        description="If cache files are older than the specified max age, they are deleted on startup")

    SKIP_USER_AGENT = _ConfigParamData(
        "skipuseragent",
        default_value=False,
        description="Skip specification of a custom user agent")
    USER_AGENT = _ConfigParamData(
        "useragent",
        default_value="upmpdcli",
        description="User agent for api calls")

    MAX_TRACKS_FOR_NO_DISC_SPLIT = _ConfigParamData(
        "maxtracksfornodiscsplit",
        default_value=60,
        description=("Maximum number of tracks, under this value the album will not "
                     "be split to discs unless there are disc subtitles"))

    VERBOSE_LOGGING = _ConfigParamData(
        "verboselogging",
        default_value=False,
        description="General verbose logging")

    CACHED_ARTIST_LIST_CACHE_TIMEOUT_SEC = _ConfigParamData(
        "cachedartistlistcachetimeoutsec",
        default_value=300,
        description="Timeout for cached artist list")
    SEARCH_SIZE_ALBUM_LIBRARY_MAINTENANCE = _ConfigParamData(
        "searchsizealbumlibrarymaintenance",
        default_value=1000,
        description="Maximum number of albums to search in maintenance features")
    ENABLE_MAINTENANCE_FEATURES = _ConfigParamData(
        "enablemaintenancefeatures",
        default_value=False,
        description="Enable maintenance features")
    MAINTENANCE_MAX_ALBUM_LOAD_SIZE = _ConfigParamData(
        "maintenancemaxalbumloadsize",
        default_value=3000,
        description="Max number of albums to load for a single page in order to avoid timeouts")

    GENRE_VIEW_SEARCH_ALBUMS_FOR_COVER_ART = _ConfigParamData(
        "genreviewsearchalbumsforcoverart",
        default_value=False,
        description="Search albums for cover art for genres view (it might be slow)")
    ALLOW_ARTIST_COVER_ART = _ConfigParamData(
        "allowartistcoverart",
        default_value=True,
        description=("Allow to use coverArt from subsonic api for artist art. "
                     "Usually it's safe to enable. Can be slow on navidrome when spotify "
                     "is integrated because of throttling"))
    ALLOW_FAVORITES_FOR_FRONT_PAGE_TAGS = _ConfigParamData(
        "allowfavoritesforfrontpagetags",
        default_value=False,
        description="Allow to use favorites when searching images to apply to the initial view entries")
    ALLOW_SHUFFLE_RANDOM_ALBUM_FOR_FRONT_PAGE_TAGS = _ConfigParamData(
        "allowshufflerandomalbumsforfrontpagetags",
        default_value=True,
        description="Allow to shuffle random albums when selecting image for initial view entries")

    DEFEAT_COVER_ART_URL = _ConfigParamData(
        "defeatcoverarturl",
        default_value=False,
        description="Allows to entirely defeat loading of cover art")
    LOG_WITH_TIMESTAMP = _ConfigParamData(
        "logwithtimestamp",
        default_value=True,
        description="Adds a timestamp to log entries")

    # 250 seems a good compromise, still quite fast
    # 500 is still the absolute max
    MAX_RANDOM_SONG_LIST_SIZE = _ConfigParamData(
        "maxrandomsonglistsize",
        default_value=250,
        description="Max number of random songs to display")

    SET_ALBUM_ARTIST_ROLE_ALBUMARTIST = _ConfigParamData(
        "setalbumartistrolealbumartist",
        default_value=False,
        description="Enable set the role 'albumartist' in album")

    ALLOW_SONG_DIDL_ALBUMARTIST = _ConfigParamData(
        "allowsongdidlalbumartist",
        default_value=False,
        description="Allow to add DIDL fragment for album artist in song")

    LOG_INTERMEDIATE_URL = _ConfigParamData(
        key="logintermediateurl",
        default_value=False,
        description="Display the intermediate track urls")

    ENABLE_TRACK_INTERMEDIATE_URL = _ConfigParamData(
        key="enabletrackintermediateurl",
        default_value=True,
        description="Create intermediate track URLs that will be processed by the trackuri method")

    ENABLE_COVER_ART_INTERMEDIATE_URL = _ConfigParamData(
        key="enablecoverartintermediateurl",
        default_value=True,
        description="Create intermediate cover art URLs that will be processed by the trackuri method")

    ENABLE_RANDOM_ID = _ConfigParamData(
        key="enablerandomid",
        default_value=False,
        description=("Generate a random id on each identifier entry, "
                     "might be useful with Linn Kazoo as this will "
                     "defeat its excessive caching"))

    PRELOAD_SKIP_FIRST = _ConfigParamData(
        "preloadskipfirst",
        default_value=0,
        description=("Set to 1 if you want to skip first iteration (useful when testing)"))

    # TODO maybe remove this?
    PRELOAD_MAX_DELTA_SEC = _ConfigParamData(
        key="preloadmaxdeltasec",
        default_value=0,
        description=("Preload data only if oldest update is before current time minus this delta"))

    PRELOAD_INTERVAL_SEC = _ConfigParamData(
        "preloadintervalsec",
        default_value=3 * 3600,
        description=("Interval in seconds between preload iterations"))

    PRELOAD_VERBOSE_LOGGING = _ConfigParamData(
        key="preloadverboselogging",
        default_value=False,
        description=("Verbose logging while preloading"))

    # TODO maybe remove this? (should be mandatory)
    PRELOAD_ARTISTS = _ConfigParamData(
        key="preloadartists",
        default_value=True,
        description=("Preload artists at plugin startup time"))

    # TODO maybe remove this? (should be mandatory)
    PRELOAD_ALBUMS = _ConfigParamData(
        key="preloadalbums",
        default_value=True,
        description=("Preload albums at plugin startup time, requires preloadartists"))

    # TODO maybe remove this? (should be mandatory)
    PRELOAD_SONGS = _ConfigParamData(
        key="preloadsongs",
        default_value=True,
        description=("Preload songs at plugin startup time, requires preloadalbums"))

    ALLOW_DUPLICATE_ALBUMS = _ConfigParamData(
        key="allowduplicatealbums",
        default_value=True,
        description=("Show entries that will display albums with the same title and same title/version, if any"))

    BROWSE_WITHOUT_CACHE = _ConfigParamData(
        key="browsewithoutcache",
        default_value=False,
        description=("Set value of no_cache when browsing the library"))

    SEARCH_WITHOUT_CACHE = _ConfigParamData(
        key="searchwithoutcache",
        default_value=True,
        description=("Set value of no_cache when browsing search results"))

    TRACE_PERSISTENCE_OPERATIONS = _ConfigParamData(
        key="tracepersistenceoperations",
        default_value=False,
        description=("Trace persistence operations"))

    MINIMIZE_IDENTIFIER_LENGTH = _ConfigParamData(
        key="minimizeidentifierlength",
        default_value=True,
        description=("Set value to true/1 in order to minimize the length of identifiers, "
                     "this might solve issues with some Denon AVR, "
                     "but will create lots of database entries. "
                     "If disabled, the identifier strings might be a lot longer but "
                     "no dedicated entries will be created on the database"))

    PURGE_IDENTIFIER_CACHE = _ConfigParamData(
        key="purgeidentifiercache",
        default_value=False,
        description=("Purge the identifier cache records created by id caching"))

    EXECUTE_VACUUM = _ConfigParamData(
        key="executevacuum",
        default_value=False,
        description=("Execute VACUUM on startup (reduce db size)"))

    CACHED_REQUEST_TIMEOUT_SEC = _ConfigParamData(
        key="cachedrequesttimeoutsec",
        default_value=30,
        description=("Timeout for cached requests in seconds"))

    MAX_FAVORITE_SONGS_PER_PAGE = _ConfigParamData(
        key="maxfavoritesongsperpage",
        default_value=250,
        description=("Max favorite songs displayed as a list"))

    MAX_FAVORITE_CONTAINERS_PER_PAGE = _ConfigParamData(
        key="maxfavoritesongcontainersperpage",
        default_value=100,
        description=("Max favorite song containers per page"))

    ENABLE_FAVORITE_SONGS_PAGINATED_VIEW = _ConfigParamData(
        key="enablefavoritesongspaginatedview",
        default_value=False,
        description=("Enable legacy view to show a paginated view of favorite songs, "
                     "this one has the advantage to give easier access to related artist(s)"))

    CUSTOM_HEADERS_FILE_NAME = _ConfigParamData(
        key="customheadersfilename",
        default_value="",
        description=("Location of a file with custom headers. Format should be same as an ENV file"))

    REDACT_CUSTOM_HEADERS = _ConfigParamData(
        "redactcustomheaders",
        default_value=True,
        description="Redact custom headers if enabled")

    RECENTLY_PLAYED_SONGS_MAX_SONGS = _ConfigParamData(
        "recentlyplayedsongsmaxsongs",
        default_value=100,
        description="Maximum number of recently played songs to show")

    RECENTLY_PLAYED_SONGS_MAX_ALBUMS = _ConfigParamData(
        "recentlyplayedsongsmaxalbums",
        default_value=10,
        description="Maximum number of albums to be loaded in order to retrieve recently played songs")

    RECENTLY_PLAYED_SONGS_BACKLOG_PROC_AFTER_LAST_ALBUM = _ConfigParamData(
        "recentlyplayedsongsbacklogprocafterlastalbum",
        default_value=False,
        description=("Allow backlog processing after last loaded album, "
                     "can lead to slightly inaccurate in the final results if enabled"))

    ALLOW_MIX_ALBUM_VERSIONS = _ConfigParamData(
        "allowmixalbumversions",
        default_value=True,
        description=("Allow to mix songs from multiple versions of the same album, "
                     " instead of presenting multiple versions"))

    STRIP_VERSION_FROM_TITLE = _ConfigParamData(
        "stripversionfromtitle",
        default_value=True,
        description=("Strip album version from title"))

    MUSIC_FOLDER_ID = _ConfigParamData(
        "musicfolderid",
        default_value=None,
        description=("Filter using the specified music folder id"))

    ALLOW_ARTIST_DUPLICATE_ALBUM_TITLE = _ConfigParamData(
        "allowartistduplicatealbumtitle",
        default_value=True,
        description=("Add an entry which will display albums with the same title, if any"))

    ALLOW_ARTIST_DUPLICATE_ALBUM_TITLE_VERSION = _ConfigParamData(
        "allowartistduplicatealbumtitleversion",
        default_value=True,
        description=("Add an entry which will display albums with the same title and version, if any"))

    ENABLE_ALBUM_PROPERTY_KEY_LABEL_INITIAL_F1 = _ConfigParamData(
        "enablealbumpropertykeylabelinitialf1",
        default_value=False,
        description=("Enable the album property key label initial"))

    ENABLE_ALBUM_PROPERTY_KEY_LABEL_INITIAL_F2 = _ConfigParamData(
        "enablealbumpropertykeylabelinitialf2",
        default_value=False,
        description=("Enable the album property key label initial (first two)"))

    ENABLE_ALBUM_PROPERTY_KEY_LABEL_INITIAL_F3 = _ConfigParamData(
        "enablealbumpropertykeylabelinitialf3",
        default_value=False,
        description=("Enable the album property key label initial (first three)"))

    ENABLE_ALBUM_PROPERTY_KEY_HAS_COVER_ART = _ConfigParamData(
        "enablealbumpropertykeyhascoverart",
        default_value=True,
        description=("Enable the album property key 'Has Cover Art'"))

    ENABLE_ALBUM_PROPERTY_KEY_HAS_MUSICBRAINZ = _ConfigParamData(
        "enablealbumpropertykeyhasmusicbrainz",
        default_value=True,
        description=("Enable the album property key 'Has MusicBrainz'"))

    PRELOAD_SEARCH_SIZE = _ConfigParamData(
        "preloadsearchsize",
        default_value=25,
        description=("Search count during preload, defaults to 100"))

    PRELOAD_LOG_EVERY_N_SEARCHES = _ConfigParamData(
        "preloadlogeverynsearches",
        default_value=20,
        description=("How often we want a feedback of what's loading"))

    PRELOAD_YIELD_MILLISEC = _ConfigParamData(
        "preloadyieldmillisec",
        default_value=10,
        description=("How much to wait in order to allow the main thread "
                     "and avoid those 'locked database' errors"))

    DATABASE_TIMEOUT = _ConfigParamData(
        "databasetimeout",
        default_value=30,
        description=("Specify the timeout for the database"))

    DATABASE_BUSY_TIMEOUT = _ConfigParamData(
        "databasebusytimeout",
        default_value=30,
        description=("Specify the busy timeout for the database"))

    ENABLE_SELF_TESTING = _ConfigParamData(
        "enableselftesting",
        default_value=0,
        description=("Enable automatic self testing (especially useful when developing)"))

    MAPPING_FILE_GROUPINGS = _ConfigParamData(
        "mappingfilegroupings",
        default_value=None,
        description=("Use a custom mapping file for groupings"))

    MAPPING_FILE_GENRES = _ConfigParamData(
        "mappingfilegenres",
        default_value=None,
        description=("Use a custom mapping file for genres"))

    MAPPING_FILE_LABELS = _ConfigParamData(
        "mappingfilelabels",
        default_value=None,
        description=("Use a custom mapping file for record labels"))

    @property
    def key(self) -> str:
        return self.value.key

    @property
    def default_value(self) -> Any:
        return self.value.default_value

    @property
    def description(self) -> str:
        return self.value.description


config_param_dict: dict[str, ConfigParam] = {param.key: param for param in ConfigParam}


class _TranscodingInfoData(NamedTuple):
    codec: str
    default_bitrate: int
    default_bitdepth: int


class TranscodingInfo(Enum):
    OPUS = _TranscodingInfoData(codec="opus", default_bitrate=512, default_bitdepth=0)
    OGG = _TranscodingInfoData(codec="ogg", default_bitrate=500, default_bitdepth=0)
    MP3 = _TranscodingInfoData(codec="mp3", default_bitrate=320, default_bitdepth=0)
    FLAC = _TranscodingInfoData(codec="flac", default_bitrate=0, default_bitdepth=16)

    @property
    def codec(self) -> str:
        return self.value.codec

    @property
    def default_bitrate(self) -> int:
        return self.value.default_bitrate

    @property
    def default_bitdepth(self) -> int:
        return self.value.default_bitdepth


def __get_transcoding_information_by_codec(codec: str) -> TranscodingInfo | None:
    current: TranscodingInfo
    for current in TranscodingInfo:
        if current.codec.lower() == codec.lower():
            # found!
            return current
    return None


def get_default_bitrate_by_codec(codec: str) -> int | None:
    info: TranscodingInfo | None = __get_transcoding_information_by_codec(codec=codec)
    return info.default_bitrate if info else None


def get_default_bitdepth_by_codec(codec: str) -> int | None:
    info: TranscodingInfo | None = __get_transcoding_information_by_codec(codec=codec)
    return info.default_bitdepth if info else None


class ThingName(Enum):
    ALBUM = "album"
    ARTIST = "artist"
    ALBUM_ARTIST = "albumartist"
    PERFORMER = "performer"
    CONDUCTOR = "conductor"
    COMPOSER = "composer"


class RoleName(Enum):
    ALBUM_ARTIST = ThingName.ALBUM_ARTIST.value
    ARTIST = ThingName.ARTIST.value
    PERFORMER = ThingName.PERFORMER.value
    CONDUCTOR = ThingName.CONDUCTOR.value
    COMPOSER = ThingName.COMPOSER.value


class MediaType(Enum):
    ARTIST = ThingName.ARTIST.value
    ALBUM = ThingName.ALBUM.value


class _NameTranslatorData(NamedTuple):
    name_key: str
    display_name: str


class NameTranslator(Enum):
    ARTIST = _NameTranslatorData(ThingName.ARTIST.value, "Artist")
    ALBUM_ARTIST = _NameTranslatorData(ThingName.ALBUM_ARTIST.value, "Album Artist")
    PERFORMER = _NameTranslatorData(ThingName.PERFORMER.value, "Performer")
    CONDUCTOR = _NameTranslatorData(ThingName.CONDUCTOR.value, "Conductor")
    COMPOSER = _NameTranslatorData(ThingName.COMPOSER.value, "Composer")

    @property
    def name_key(self) -> str:
        return self.value.name_key

    @property
    def display_name(self) -> str:
        return self.value.display_name


class _ExplicitStatusData(NamedTuple):
    tag_value: str
    display_value: str
    display_value_long: str


class ExplicitDisplayMode(Enum):
    SHORT = auto()
    LONG = auto()


class ExplicitStatus(Enum):
    EXPLICIT = _ExplicitStatusData("explicit", "E", "Explicit")
    CLEAN = _ExplicitStatusData("clean", "C", "Clean")


def get_explicit_status_by_display_value_short(short_explicit_status: str | None) -> ExplicitStatus | None:
    if not short_explicit_status:
        return None
    es: ExplicitStatus
    for es in ExplicitStatus:
        if es.value.display_value == short_explicit_status:
            return es
    return None


class UpnpMeta(Enum):
    GENRE = "genre"
    ARTIST = "artist"


class MetadataMaxLength(Enum):
    ALBUM_PATH = 128


class Separator:
    DISC_NUMBER_SEPARATOR: str = ","
    GENRE_FOR_ARTIST_SEPARATOR: str = ","

    def __init__(self):
        raise TypeError("Separator is a namespace class and cannot be instantiated.")


class _SupportedImageTypeData:

    def __init__(self, extension_list: list[str], content_type_list: list[str]):
        if not extension_list:
            raise ValueError("extension_list must not be empty")
        if not content_type_list:
            raise ValueError("content_type_list must not be empty")
        self._extension_list: list[str] = [x for x in extension_list]
        self._content_type_list: list[str] = [x for x in content_type_list]

    @property
    def extension_list(self) -> list[str]:
        return self._extension_list

    @property
    def content_type_list(self) -> list[str]:
        return self._content_type_list


class SupportedImageType(Enum):
    JPG = _SupportedImageTypeData(extension_list=["jpg", "jpeg", "jpe"], content_type_list=["image/jpeg"])
    PNG = _SupportedImageTypeData(extension_list=["png"], content_type_list=["image/png"])

    @property
    def extension_list(self) -> list[str]:
        return list(self.value.extension_list)

    @property
    def content_type_list(self) -> list[str]:
        return list(self.value.content_type_list)


class MaxLength(Enum):
    ALBUM_PATH = 65535
