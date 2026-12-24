# Subsonic Plugin Release Notes

## Release 0.10.2

- Metadata: add Play count at track level
- Metadata: add Play count at album level
- Full scan (includes expensive song preload) now happens every PRELOAD_FULL_SCAN_EVERY iterations (default: 8)
- Improve performance of preload_artists (avoid update metadata and roles when there are no changes, prune changed using not in)
- Improve performance of preload_album (avoid loading album_metadata one by one)
- Improve performance of preload_album (avoid saving album_metadata_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_properties_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_artist_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_genre_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_disc_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_mood_v1 when there are no changes)
- Improve performance of preload_album (avoid saving album_release_type_v1 when there are no changes)
- Improve performance of preload_album (reuse calculated values insted of rebuilding)
- Improve performance of preload_songs (avoid loading song_metadata one by one)
- Improve performance of preload_songs (avoid saving song_metadata_v1 when there are no changes)
- Improve performance of preload_songs (avoid saving song_album_artist_v1 when there are no changes)
- Improve performance of preload_songs (avoid saving song_artist_v1 when there are no changes)
- Improve performance of preload_songs (avoid saving song_contributor_v1 when there are no changes)
- Preload: pruning is done using list[str] for keys for artist, album and song metadata tables
- Preload: new defaults preloadsearchsize to 250 and preloadlogeverynsearches to 2 (we still see a log every 500 elements)
- Preload: corrected yield time calculation
- Log a warning when an artist without roles is encountered during preloading

## Release 0.10.1

- Drop MINIMIZE_IDENTIFIER_LENGTH and stick with default behavior
- More coverage for the "Featured" information
- Actually retrieve genres for artist roles other than album artist and artist
- Artist lists: load artist metadata and genres in batch instead of one query per artist
- Metadata: add contributors, track id and album id to songs, optionally using subrole (`metadatausecontributorsubrole`)
- Song Contributors: avoid duplications (responses can expose duplication, on LMS at least)
- Metadata: add musicbrainz id to tracks (visible in upplay)
- Metadata: avoid to duplicate album title in song metadata
- Metadata: truncate album path more precisely
- Metadata: reduce multiple album paths to their common path, when one exists
- Metadata: reload artist metadata on navigable album, when mb id is set, artist id is set but we don't have artist mb id (yet)
- Metadata: add song_directory to song_metadata_v1 table
- Metadata: add disc title to song
- Mapping: the `value` of a `match` entry accepts a list of strings; the entry matches when any of them matches (logical OR, like multiple `what` and `match_mode` values)
- Mapping: support `album_path` as a `what` property for groupings (each album path is evaluated independently)
- Mapping: trim `match` values also when `case_sensitive` is true
- Mapping: accept non-string scalars in `what` and `value` lists consistently, and ignore malformed entries instead of failing
- Docs: update the labels and groupings mapping documentation
- Security: replaced two static images that actually were html
- Security: validated item_id in __build_cover_art_url (avoid path traversal and arbitrary file write/delete)
- Initial items of the plugin now load much faster using the internal database instead of querying the server for random albums
- Drop now unused ALLOW_SHUFFLE_RANDOM_ALBUM_FOR_FRONT_PAGE_TAGS
- Server side scrobbling is deprecated as with BubbleUPnP it might generate unwanted scrobbles
- Dropped DUMP_ALBUM_SORTABLE_DATE
- General code cleanup, fixes and optimizations

## Release 0.10.0

### Important notes

- Due to changes in id generation, an automatic migration purges the 'iid_codec' partition in the table kv_cache_v1. As a consequence, you can get an transitory error if you resume navigation after a server restart, but typical only happens when using upplay as the control point AFAIK, as the others will just drop a disappearing (restarting) server.

### List of changes

- The subsonic-connector is now embedded as a few changes were needed (normal SDLC would have been too slow)
- Tags have a description, which will be visible when using upplay
- Entries have Featured Album, Artist and/or Playlist as metadata when they they use some cover art (available when using upplay)
- Metadata: avoid to display the same artist twice under distinct tags
- AlbumMetadata now collects artist musicbrainz id during preloading
- Persistence: use json array instead of comma separated strings for genre list in album metadata
- Persistence: use json array instead of comma separated strings for album path in album metadata
- Show Genres using album browsing instead of subsonic api if preloading is enabled (faster and sorted)
- Add functionalities for remapping, currently for Genres and Groupings
- Album Browser: vary representative album per property key without random sort (much faster)
- Album Browser: support for Groupings
- Album Browser: avoid to present a key that only has one value, then would select the exact same set of albums
- Album Browser: allow to define which properties allow the "None" item (by code only for now)
- Album Browser: Labels presented by occurrence count, descending
- Album Browser: keys for album with tracks, album with duration, album with tracks and duration, album with hash of track durations
- Album Browser: browse album artist by initial (by 1 or 2 letters) portion of their words (Pink Floyd -> {"P", "F"}, {"PI", "FL"})
- Albums: present "Duplicate by Title" and "Duplicate by title/version" entries only if needed
- Albums: use cover art coming from duplicate albums for "Duplicate by Title/Version" entries
- Navigable Album: present other albums by the same artist_id and same title (if any)
- Search: improve search for kind `artist` using offset and count (allow empty query)
- Preloading: now executes every `preloadintervalsec` seconds (defaults to 3 hours)
- Preloading: preload songs considers album data again (was broken by 0.9.18)
- Preloading: preserve album replay gain
- Preloading: add parameter `preloadyieldmillisec`, defaults to 5 (a higher value can help preventing some transitory 'database locked' errors)
- Preloading: add `preloadsearchsize` configuration parameter, defaults to 100 (a low value can help with those transitory 'database locked' errors)
- Preloading: add `preloadlogeverynsearches` to reduce logging, e.g. if `preloadsearchsize` is 100 and preloadlogeverynsearches is 5, we get logs every 500 entries
- In Artist view, avoid to present some artist by the same name if that has all the albums included in the albums by the 'main' artist (happens with composers sometimes)
- Configuration variable APPEND_CODECS_TO_ALBUM now defaults to False
- Metadata: add support for album/track comment
- Metadata: add support for grouping
- Persistence: store album comment (from song comments having the same comment over the whole album)
- Rename dumb choice of config variable name: SHOW_PATHS_IN_ALBUM -> SHOW_ALBUM_PATHS_IN_LOG
- Rename dumb choice of config variable key: showpathsinalbum -> showalbumpathsinlog
- Artist view: offer album browser entries (as Album Artist, as Artist, Artist/Contributor and as Contributor if relevant)
- Song Metadata: also collect song artist along with contributors
- Artist View: avoid to present an Artist with same name if musicbrainz_id is different
- Fix saving of album average bitrate
- Track last played metadata set to "Never" when there is no data, so we get the information in upplay
- Add year to track metadata (visible on upplay)
- Database timeout configurable (defaults to 30 seconds)
- Database busy timeout configurable (defaults to 30 seconds)
- General code cleanup, fixes and optimizations

## Release 0.9.18

- Avoid to replicate artist name when already set in 'dc:title'
- Initial caching does not keep an open connection during all the process
- Fixed caching issue with list of newest albums
- Metadata: add explicit status, suffix, bitrate, bit depth & sample rate to track
- Album Property Key now allows sorting by number of occurrences (used in "Quality Badge" and "Suffix")
- Album Property Key now allows a conversion to be applied before sorting (used in "Resolution" and "Lossless")
- Album browser: show badge in matching albums
- Album Property Key: add album_version, album_title, album_mb_id
- Album Property Key: add requirements so some keys appear only when there is a selection on other keys
- Album Property Key: album version is splitted by the "/" separator (this needs configurability)
- Album Property Key: channel count sorted by occurrencies descending
- Album Property Key: channel count formatted to stereo, mono when appropriate
- Album Property Key: year is available when decade is selected
- Album browser: corrected show version in matching albums (use correct configuration key)
- Artists from a genre: fix use of set which does not guarantee insertion order (so we got mixed elements after first page)
- Artist Focus: fix application crash when clicking Focus from an artist
- Avoid to hide the artist we started navigation from when showing Appearances (was really confusing)
- Fix wrong Lossless status when album has both lossless and lossy tracks in some cases
- General code cleanup, fixes and optimizations

## Release 0.9.17

- BREAKING: Changed default for `purgeidentifiercache` to False
- Improve album metadata retrieval and updating
- Log ConfigParam values at plugin startup
- Review ElementType and avoid style warnings
- Avoid naive datetime instances
- Add new entries on albums to search duplicates by title and title/version
- The new duplicate search entries can be disabled using `allowduplicatealbums`
- Refresh album metadata when loading ElementType.ALBUM
- Defaults for missing discnumber and tracknumber are set to 1
- General code cleanup, fixes and optimizations

## Release 0.9.16.2

- This fixes issue [#173](https://framagit.org/medoc92/upmpdcli/-/work_items/173): add "offset" and "total"

## Release 0.9.16.1

- This fixes issue [#172](https://framagit.org/medoc92/upmpdcli/-/work_items/172): avoid to put None in tuple

## Release 0.9.16

- Notify user of a search with an empty value
- Fix downloading of cover art using custom headers
- General code cleanup, fixes and optimizations

## Release 0.9.15.1

- Restored functionality after accidental changes done during work for Tidal Plugin

## Release 0.9.15

- Execute vacuum is now disabled by default (slows down initialization)
- Some more technical album property key are disabled by default: Label Initial, Has Cover Art, Has MusicBrainz
- Each album property key has a raw key, defined by property name to lowercase and without underscores
- Example raw property key for HAS_COVER_ART is `hascoverart`
- Individual album property keys can be enabled/disabled using `enablealbumpropertykeyxxxx` for each raw key
- General code cleanup, fixes and optimizations

## Release 0.9.14

- Initial support for replay gain
- Album track quality summary column is now populated also during initialization phase
- Execute initial_caching after setup operations (avoid a `closed database` exception)
- General code cleanup, fixes and optimizations

## Release 0.9.13

- Add `mood` metadata also at track level
- Add Resolution to album property keys
- AlbumBrowser key selection improved
- Improve browsing when preloading is still in progress
- Merge album versions now also uses the track title as key (and also replaces some weird chars, more work is likely to be needed)
- More sensible sorting and formatting methods for bit depths and sampling rates
- Artist Roles uses artist_sort_name instead of artist_name
- Avoid artist_sort_name to be null with new migration (set to artist_name if null)
- Album Browser: label initial to be upper case
- Add new view "Albums with duplicate titles" in Artist view (can be disabled with `allowartistduplicatealbumtitle`)
- Add new view "Albums with duplicate title/version pairs" in Artist view (can be disabled with `allowartistduplicatealbumtitleversion`)
- General code cleanup, fixes and optimizations

## Release 0.9.12

- More support for music folder id, hopefully complete now (see [this issue](https://github.com/GioF71/upmpdcli-plugins/issues/40))
- Remove now unused method for setting album metadata
- General code cleanup, fixes and optimizations

## Release 0.9.11

- Improve "strip version" to also support square brackets
- Support music folder id when possible (configured using `musicfolderid`)
- Music Folder ids and names are displayed during the initialization phase

## Release 0.9.10

- Merge album versions by default (`allowmixalbumversions`), selecting best track by disc number / track number using quality metadata
- Strip version from album as we already handle version separately (can be disabled setting `stripversionfromtitle` to `0`)
- General code cleanup, fixes and optimizations

## Release 0.9.9

- ALBUM_LAST_PLAYED set to "Never" if the is no information about when the album has been last played
- Preload happens in a separate thread, upmpdcli should not crash when media server is accessed during preload (see [#issue 642](https://github.com/GioF71/upmpdcli-docker/issues/642))

## Release 0.9.8

- Album browser: add suffix
- Album browser: add keys for label first letter, first two, first three, disabled by default
- Add metadata entry for Album quality (quality badge) also for Album Browser entries for "Matching Albums"
- Remove now obsolete maintenance feature "Album without Musicbrainz"
- Remove now obsolete maintenance feature "Album without CoverArt"
- Remove now obsolete maintenance feature "Album without Genre"
- Add Album Property for Album Cover Art (values are just yes or no), so we can find those albums that are missing a cover art
- Add Album Property for Album Artist (collects artist/album artist available at the album level)
- Album Browser: avoid to show a key if there is only one value and no album missing the key (so that value would select all the albums)
- General code cleanup, fixes and optimizations

## Release 0.9.7

- Add album property key LABEL_INITIAL (gets us easier navigability for LABELs)
- Album browser: append version to matching album if configured (with `allowversioninalbumview` or `allowversioninalbumcontainer`), and if the album title doesn't already end with the version
- Show album performance improvement (avoid calling on_album twice and avoid multiple commits)
- Handle missing artist sort name gracefully
- Reduce verbosity for (skipped) migrations
- Add Album Property for Album MusicBrainz Id (values are just yes or no), so we can find those poorly tagged albums more easily
- General code cleanup, fixes and optimizations

## Release 0.9.6

- AlbumBrowser now uses queries (much faster!)
- Artist Role: we can now set a display value set for some roles (first and only for now is albumartist)
- Album browser: append artist to matching album if configured (with `allowappendartistinalbumview` or `allowappendartistinalbumcontainer`)
- Album browser: append year to matching album if configured (with `appendyeartoalbumview` or `appendyeartoalbumcontainer`)
- Add APE to AudioCodec enum
- Remove obscure configuration variables for adding album id to album entries
- Performance improvements

## Release 0.9.5

- Album browser: performance improvements
- Improvements in recently played songs
- General code cleanup, fixes and optimizations

## Release 0.9.4

- Add support for http custom headers (`customheadersfilename`), requires proxy mode
- Store "starred" to Artist, Album and Song metadata table
- Search artist by name now uses the preloaded data if available (much faster and accurate!)
- Implemented search playlists by name
- Implemented recently played songs

## Release 0.9.3

- Renamed album property key ALL_ARTISTS to ARTIST_CONTRIBUTOR (a reload will be required)
- Add routine to purge old/removed album property keys
- Avoid to hide keys with too many values (typically > 100): show in pages instead
- Removed paginated Favorite Songs view by default (would overlap random songs)
- Favorite Songs now displays up to 250 (by default) songs, otherwise will show containers to access subsets of favorite songs
- Add support for record labels in album browser
- General code cleanup, fixes and optimizations

## Release 0.9.2

- Album browser: performance improvements

## Release 0.9.1

- Implemented optional artist, album and song preloading (enabled by default)
- New feature: Album browser (requires preloading to be active), offers filtering by various criteria
- Add threshold for artist preloading (avoid reloading if oldest cached is not older than now - threshold)
- Get rid of unnecessary in-memory caching on top of sqlite db
- Configurability for no_cache when showing library or search results
- Add support for some Denon AVR (see [this issue](https://github.com/GioF71/upmpdcli-docker/issues/608)) with new configuration variable MINIMIZE_IDENTIFIER_LENGTH (`minimizeidentifierlength`)
- Add support intermediate url for cover art (Moode Audio now displays cover art beautifully!)
- Remove obscure configuration variables for adding album/track count to album entries
- Reduce verbosity when unnecessary
- Avoid to load every artist when showing Additional Artists entries
- General code cleanup, fixes and optimizations

## Release 0.8.29

- Create configuration ENABLE_RANDOM_ID (`enabledrandomid`), disabled by default (increases the length of IDs if enabled, but it is useful with Linn Kazoo)
- Avoid to set bitRate to 0
- Move configuration variable `skipintermediateurl` to ConfigParam
- Create configuration ENABLE_RANDOM_ID (`skiprandomid`), if disabled, the length of IDs is reduced
- Reduced length of many ElementType
- ElementType names are now auto-generated, as short as possible
- TagType names are now auto-generated, as short as possible
- Avoid to set bitDepth to 0 (lossy streams)
- Updated config.md to reflect default value changes for `allowsongdidlalbumartist`
- ALLOW_SONG_DIDL_ALBUMARTIST (subsonicallowsongdidlalbumartist) to default to 0, as it breaks scrobblers
- Add support for GetAlbumList2 with type alphabeticalByName and alphabeticalByArtist
- Correct res entry from kbs to res:bitrate in streaming information
- Add support for size in streaming information, but only when there is no transcoding for now
- General code cleanup, fixes and optimizations

## Release 0.8.25

- Add song information like mimetype, sampleFrequency, bitsPerSample, and nrAudioChannels also when responding to ElementType.TRACK (BrowseMetadata)
- General code cleanup, fixes and optimizations

## Release 0.8.24

- Support BubbleUPnP searches: add ability to search albums by song title
- Support BubbleUPnP searches: add ability to search songs by song title
- Support BubbleUPnP searches: when searching albums by song title, we also search by album title
- Support BubbleUPnP searches: add ability to search artists by title (referred to artist, album or songs)
- Add generate_config.py so I can generate config.md from the ConfigParam enumerated
- Fixed wrong key for artist in Song
- DIDL fragment for album artist role is now configurable, enabled by default
- Append Artists to Albums now always default to false for album view and search result
- Only show quality badge in album containers by default
- Add description of configuration parameters in constants.py
- Do not append roles to artists by default
- Add initial support for BubbleUPnP features "Albums by artist" and "Tracks by artist"
- Cache artist id lists by artist display name and use them when searching (see use case above, more to implement)
- General code cleanup, fixes and optimizations
- Make favorite song list playble (see [issue 590](https://github.com/GioF71/upmpdcli-docker/issues/590))
- build_didlfrag: role does not need escaping
- General code cleanup, fixes and optimizations
- Make random song list playble (see [issue 585](https://github.com/GioF71/upmpdcli-docker/issues/585))
- Random song list shows 250 items by default, configurable using `subsonicmaxrandomsonglistsize`

## Release 0.8.20

- Add escaping to value in build_didlfrag

## Release 0.8.19

- Use displayArtist instead of artist from Albums
- Use displayArtist instead of artist from Songs
- Use displayArtist instead of artist from Playlist entries
- Fix classtype for Playlists
- Add artist to song entries
- Add upnp:artist with role="AlbumArtist" for Songs (see [this post](https://github.com/GioF71/upmpdcli-docker/discussions/583#discussioncomment-15244289)) (thank you @medoc92 for the precious assistance!)

## Release 0.8.18

- Correct documentation for `subsonicitemsperpage` in documentation
- Improve detection of albums where an artist just appears while not being a main artist (see [this post](https://forum.wiimhome.com/threads/lms-not-that-one-the-other-one.8170/post-161556))

## Release 0.8.17

- Fix [issue 151](https://framagit.org/medoc92/upmpdcli/-/issues/151) Mimetypes should reflect transcoding settings
- Fix issue with transcoding bitrate (see [issue 149](https://framagit.org/medoc92/upmpdcli/-/issues/149))
- Add default values for transcoding bitrate as a fallback set of values
- Add try except block in trackuri in order to handle track_ids that do not actually represent a song

## Release 0.8.15

- Improve badge assignment for "HD" when not all files share the same format
- New upmpd metadata "last played" for albums and tracks

## Release 0.8.14

- Fixed bug in search (passing wrong variable)

## Release 0.8.13

- Reverted change on method name get_album_path_list
- Add configuration parameter `defeatcoverarturl` (DEFEAT_COVER_ART_URL) to defeat cover art retrieval
- Avoid duplicate cache lookups when showing list of albums
- Improved logging with timestamp, configurable with `logwithtimestamp`, enabled by default
- General code cleanup, fixes and optimizations
- Improve logging in order to identify bottlenecks

## Release 0.8.12

- Improve logging when handling a playlist
- Add quality metadata to playlist items
- Bump to subsonic-connector 0.3.10 (nice performance improvement)

## Release 0.8.11

- Caching code move to common (get, put)
- SQL generation code moved to common (simple update, select, delete)
- Replace queries with code-generated
- Improve detection of appearances of an artist among its albums
- Column names have a dedicated enum in persistence.py
- General code cleanup, fixes and optimizations

## Release 0.8.10

- Cache and show genres metadata for artist
- View Artist/Focus/Similar Artists: fix cover art retrieval
- Display artist roles correctly in metadata
- Display artist media type in metatata when available
- General code cleanup, fixes and optimizations
- Improve musicbrainz support for releasetype

## Release 0.8.9

- Improved badge calculation algorithm (suffixes treated case-insensitively)
- Fixed bug which would prevent Kodi playback

## Release 0.8.8

- Add support for Oldest albums view [see issue](https://github.com/GioF71/upmpdcli-plugins/issues/36)
- Update manual
- Add config.md file as documentation for all the variables
- Image Caching robustness: checks on existance, content_type and extensions
- General code cleanup, fixes and optimizations

## Release 0.8.7

- BUG: would not show "Favorite Songs" if there is not at least one starred Album
- Add support for release date

## Release 0.8.6

- Metadata: album track qualities are made available as metadata, grouped by badge (example value for album with tracks of different qualities: `24/44 (10 songs), 24/48 (1 song)`)
- Metadata: avoid album track qualities to list too many formats, for better readability
- Initial presentation, the "Artists" tile is now faster to show
- Metadata: improved display of artists from a song (should do this for playlists also)
- Improve responsiveness of initial page
- Avoid possible timeouts in maintenance page "Albums without MusicBrainz", by reading up to 3k albums before forcing a Next button
- Add view for albums without CoverArt id (requires to set `subsonicenablemaintenancefeatures` to `1`)
- Add view for albums without Genre (requires to set `subsonicenablemaintenancefeatures` to `1`)

## Release 0.8.5

- Better selection of album when retrieving coverArt for entries that lead to album lists for a given artist
- Fix functionality and improve performance when showing artists for a given genre
- Add support for "moods"

## Release 0.8.4

- Filter out albums with no cover art when selecting image for an entry
- General code cleanup, fixes and optimizations
- Review Artists view using search3 instead of getArtists (see [this issue](https://github.com/epoupon/lms/issues/677))
- Add view for albums without MusicBrainz id (requires to set `subsonicenablemaintenancefeatures` to `1`)
- Avoid to search albums for each genre if there is no cache hit, unless `subsonicgenreviewsearchalbumsforcoverart` is set to `1`
- Execute on_album also when browsing list of albums
- Showing Artists page is faster now
- Allow to avoid to use cover art from artists (set `subsonicallowartistcoverart` to `0` for this), which can be expensive on Navidrome if Spotify is connected

## Release 0.8.3

- Make append roles to artist configurable (`subsonicappendrolestoartist`)
- Show song selection from album only if needed
- Improved song selection functionality
- Split multi-disc albums (especially useful with collections with lots of tracks which can be slow to display)
- Split of multi-disc albums does not happen if total number of tracks is up to 60 (by default, `subsonicmaxtracksfornodiscsplit`) and there are no disc titles
- Set class to album when showing an album version (album split over different paths, possibly duplicate)
- Add Album Artists view
- Add Composers view
- Add Conductors view

## Release 0.8.2

- Support for server path (see [this issue](https://github.com/GioF71/upmpdcli-docker/issues/522))
- Advance subsonic-connector to 0.3.10b5, allows server path

## Release 0.8.1

- Add some metadata for Songs
- Enumerated 'UpMpdMeta' moved to pycommon
- Display roles for artists in entries
- Add upmpd:artistrole metadata for Artists
- General code cleanup, fixes and optimizations

## Release 0.8.0

- Avoid to accumulate cached images indefinitely: if `subsonicenablecachedimageagelimit` is enabled, on startup, images older than `subsoniccachedimagemaxagedays` (defaults to 60) days are removed
- Show original release date and year more concisely, eg.: "1999/2000" instead of "1999 (2000)"
- Advance subsonic-connector to 0.3.10b3, allows user-agent customization

## Release 0.7.9

- Avoid use of "/".join(...) using os.path.join(...)
- Try to retrieve cached artist metadata when full artist information are not available from api
- Retrieve cover_art to save in artist metadata cache when loading an artist
- Improved performances of "Genres" view with caching
- Cover art for next button in Artists for Genre
- Add metadata: upmpd:albumpath (disabled by default, might be obtrusive)

## Release 0.7.8

- Make initial view faster by allowing caching on random albums (defaults is 30 sec)
- Add artist album count to artist metadata table
- Advance subsonic-connector to 0.3.10b2, fixed issue with some VPN-style host services like Cloudflare Tunnel
- General code cleanup and optimizations

## Release 0.7.7

- Review persistence.py
- Drop musicbrainz id by artist_id in-memory cache in favor of persistent caches (artist_metadata)
- Add artist musicbrainz id to artist metadata table
- Add album musicbrainz id to album metadata table
- Add album artist id to album metadata table
- Add cover art to next button for favorite and random songs
- Improve artist entry for album navigable view
- Add some caching in genres view (still a bit slow)
- Fixed "Similar artists" not loading
- General code cleanup and optimizations

## Release 0.7.6

- Add artist metadata using upnp:artist
- Artist is appended using a dash as the separator, instead of putting it inside square brackets
- Try to use upnp:genre for album genres
- Remove upmpd:albumgenres in favor of standard and already available upnp:genre
- Add new table kv_cache_v1 for simple key-value caches

## Release 0.7.5

- Add support for album version
- Avoid to add disc/tracks in album containers by default
- Populate fields in upmpd vendor tags:
  - albumtitle
  - albumartist
  - albumyear
  - albumoriginalreleasedate
  - albumduration
  - albumiscompilation
  - albumreleasetypes
  - albumversion
  - albumgenres
  - albumrecordlabels
  - albumexplicitstatus
  - albumquality
  - albumdisctrackcounters
  - albummusicbrainzid
  - albumid

## Release 0.7.4

- Remove unnecessary check for null album on handler_element_album_simple

## Release 0.7.3

- Review image caching, get mimetype and extension from server in order to store and serve the file properly

## Release 0.7.2

- Advance subsonic-connector to 0.3.9, fixed url encoding (covers now show in Moode Audio)
- Add All Artists (unsorted), marked others as Slow
- Disable request cache for Favorite Albums
- Reload and save coverArt for tracks when opening and album
- Introduced image caching, requires webdocument root, disabled by default
- Reduce paging for additional artists to 10
- Fixed bug that would cause to not show explicit status when dump explicit status is disabled
- Handle album that do not return an artistId, but return a list of "artists"
- Create artist entries using Artist object when possible
- Initial use of coverArt from Artist data structure
- Add logging for initialization process
- Treat codecs (suffixex) case-insensitively
- General code cleanup and optimizations

## Release 0.7.1

- Use new method available in upcoming upmpdcli 1.9.2 for retrieving the plugin path
- Changes to adapt to upcoming upmpdcli 1.9.2 (webserver document root)
- Added quality badge to album (also search results)
- Initial support for additional metadata
- General code cleanup and optimizations

## Release 0.7.0

- Albums by release type include only albums for the selected artist_id (others go to Appearances)
- Only dump explicit status if configured to do so
- Default to not show artist id even for album container

## Release 0.6.9

- Reduced request cache timeout default to 30 seconds
- Honor config.disable_navigable_album everytime we would want to create a navigable album entry
- Added two more items to album subdivision folder name prefixes
- Release number and plugin name to a new enum class in constants
- Add song selection entry for additional artist in album
- Add new method for reading config param as int from enum
- Improved configuration support
- Granular configurability for showing album mb id in album entries
- Granular configurability for showing year in album entries
- Configurability for dumping genres for album
- Granular configurability for showing album id in album entries
- Granular configurability for showing artist in album entries
- Granular configurability for showing quality badge in album entries
- Improved quality badge detection
- Allow configuration for showing disc/track count in album as search results
- More concise naming
- Better configurability of entry title for album view and album container
- Better parameter naming (maybe remove this entry when releasing)
- Optionally allow search album results to be presented as containers
- Respect show only placeholder config parameter for additional artists in album
- Readable sampling rate for lossy quality badges
- Add album count for artist with albums of a single release type
- Add album count for artist with same name
- Reviewed albums from Genre creating navigable entries
- Add cover art to next button for genre albums
- Search results show album mbid considering "show only placeholder" parameter
- Add support for showing genres in album lists
- Add optional support for showing genres in album view
- Add counters to "All Releases" and to "Appearances" album lists
- Use subsequent artist for selecting an album art for the "Next" button
- Show WARN when an album without genre is met
- Add m4a and mp3 as lossy format suffix
- General code cleanup and optimizations

## Release 0.6.8

- Introduced TODO.md file to keep track of new things to do
- Add counters to albums by release type entries
- Add support for Appearances
- Fix date support, fallback to year when original release date is missing
- Sort artist albums by date
- Show album mbid in search results
- Add album in lists after the title instead of before it
- Show artist id and mbid in additional artists view
- Show number of discs in album lists
- Show number of tracks in album lists

## Release 0.6.7

- Add support for Explicit status (ITUNESADVISORY tag for Lightweight Music Server)
- Support partial original release date
- Let user configure parameter to allow Artist in entry title for album lists
- Allow [mb] placeholder instead of full mbid
- Add additional artists entry when there are too many additional artists (limit configurable)
- Simply add artist name along with id where artists with same name as one with mbid exist
- Improved linting

## Release 0.6.6

- Some more constants are now enumerated
- Try to select albums as main artist for "Albums by release type" view if possible
- Log genres from album
- More appropriate caching for album by artist id
- Try to select albums as main artist for artist entry if possible
- Add metadata for album view in upplay
- Avoid to raise unnecessary exception for missing tracks
- Separate parameters for search limits
- Avoid to display a lot of additional artists (slow loading)
- Handle missing album more gracefully
- In artist view, show artists with same name (case-insensitively) if artist has MusicBrainz id
- In artist view, show "All Releases" only when there are more than one release types
- Configurability for mb album id caching (dumpactiononmbalbumcache)
- Case insensitive album release types
- Removed some code duplication
- Avoid some string duplication
- Handle deletion event of previously cached album_id by artist_id
- Release types default to just "album" if empty/missing

## Release 0.6.5

- Updates for lms changes about coverArt
- Some constants are now enumerated
- Support for splitting releases by type
- Improve album art for songs, prefer album

## Release 0.6.4

- Simplified class RetrievedArt
- Cache artist mb id
- Improve selection of artist art using albums
- reduce dependency on RetrievedArt
- Tag art retriever dict made private
- Initial work for album classification
- Caching for album mb id so it's more available
- Remove all remaining dependencies from old caching
- Allow to dump paths for album, useful for tagging purposes
- Advance subsonic-connector to 0.3.5
- Add optional album mbid in album view
- Initial MusicBrainz support
- Add optional artist mbid in artist entries
- Configurability for showing artist/album id around
- Add artist id in artist entries and additional artists
- Some randomization for tiles images from favorites
- Get rid of views for Album Artists (required caching)
- Artists by Genre use existing entry creator
- Get rid of precaching
- Presentation of artists by genre is much faster now
- Use random album cover for "Genres" tile
- Additional artists (work in progress)
- Improved linting

## Release 0.6.3

- Don't present Artist again from items in Artist Albums view
- Don't force expensive album/track loading for artist albums view
- Reduce default logging
- Use subsequent album as album art for "Next" in some album lists
- Bug: Changed album badge would not be saved to db

## Release 0.6.2

- Implemented Newest Albums using byYear type
- Renamed old "Newest Albums" to "Recently Added Albums"
- TagType naming review (not a feature)

## Release 0.6.1

- Fixed missing art for Favorite Albums

## Release 0.6.0

- Introduced persistency (local sqlite3 database)
- Quality badges are now persisted
- Introduced request caching for enhanced speed
- Artist views reviewed and enriched
- View "Artists (All)" removed, could lead to timeouts
- Artist views are now always paginated
- Artist views are split in "All Artists" and "Album Artists"
- Avoid to display an empty "Favorites" entry by default
- Avoid to display an empty "Playlists" entry by default
- General code cleanup and optimizations
- Collecting release notes (this file)

## Release 0.5.0

- Add quality badge on Album view (currently only supported by lightweight music server)
- Quality badge is available in Album lists when already calculated
- Cleanup of code for the trackuri method

## Release 0.4.0

- Support for bitDepth and samplingRate
- Add quality badges (server must support bitDepth and samplingRate)
- Improved performance

## Release 0.3.6

- Advance subsonic-connector to 0.3.2

## Release 0.3.5

- Changes for Kodi support (optional item numbering)

## Release 0.3.4

- Add support for originalReleaseDate
- Artists are paginated
- Add Album list from Artist

## Release 0.3.3

- Reduced logging in trackuri, could lead to failing gapless

## Release 0.3.2

- Add artist in album lists
- Progressive track numbers in Radio and Top Tracks (list mode)
- Speed up Radio entry creation (was awfully slow)
- Corrected parameter type to subsoniclegacyauth
- Handle misconfigured legacyauth
- Support for server-side scrobbling

## Release 0.3.1

- disabled nocache again as it caused issues with lms

## Release 0.3.0

- Don't present Radios if not implemented by server
- Don't present Highest Rated if not implemented by server
- Handle when getTopSongs is not implemented by server
- Recreating mime_type from suffix when needed
- Support for transcoding
- Logging for intermediate url
- Compatibility for missing artistId from album

## Release 0.2.7

- handle empty playlist
- Gonic compatibility: getSimilarSongs
- Fix playlist could not be opened

## Release 0.2.6

- Back to using intermediate url (scrobbler now supports it)
