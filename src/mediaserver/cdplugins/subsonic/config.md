# Configuration Parameters

## Read this first

The following is a non-exaustive list of the configuration options for the subsonic plugin.  
All the variable names must be prepended with `subsonic` when you add them to your upmpdcli.conf file.  
For boolean values (distinguishable because the default is True or False), you will have to use 1 or 0.

## List of variables

VARIABLE|DESCRIPTION|DEFAULT_VALUE
:---|:---|:---
allowgenreinalbumcontainer|Show genre in album container|False
allowgenreinalbumview|Show genre in album view|False
showemptyfavorites|Show the Favorites entry, even when there are none|False
showemptyplaylists|Show the Playlists entry, even when there are none|False
searchresultalbumascontainer|Show search results for albums as containers (breaks some control points, but not upplay)|False
allowappendartistinalbumcontainer|Append artist to album container|True
allowappendartistinalbumview|Append artist to album view|False
allowappendartistinsearchresult|Append artist to album search result|False
artistalbumnewestfirst|Show albums from the artist from newest to oldest (True) or the opposite (False)|True
allowqbadgeinalbumcontainer|Append quality badge to album container|True
allowqbadgeinalbumview|Append quality badge to album view|False
allowqbadgeinalbumsearchresult|Append quality badge to album search result|False
allowversioninalbumcontainer|Append version to album container|True
allowversioninalbumview|Append version to album view|True
allowversioninalbumsearchresult|Append version to album search result|True
appendyeartoalbumcontainer|Show year in album container|True
appendyeartoalbumview|Show year in album view|False
appendyeartoalbumsearchresult|Show year in album search result|False
prependnumberinalbumlist|Add number in album lists, mostly to defeat client sorting|False
showalbummbidinalbumcontainer|Show album musicbrainz id in album container|False
showalbummbidinalbumview|Show album musicbrainz id in album view|False
showalbummbidinalbumsearchres|Show album musicbrainz id in album search result|False
showalbummbidasplaceholder|Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for album is enabled|True
showartistmbid|Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for artist is enabled|False
showartistmbidasplaceholder|Show `mbid` as a placeholder for musicbrainz id, effective only if showing mb id for artist is enabled|True
whitelistcodecs|List of codecs in a whitelist because they are considered lossless, comma separated|alac,wav,flac,dsf
allowblacklistedcodecinsong|Show codecs that do not belong to whitelist in song lists|True
serversidescrobbling|Scrobble to the subsonic server when trackuri is invoked|False
dumpactiononmbalbumcache|Show actions on album cache in logs|False
setclasstoalbumfornavigablealbum|Force the navigable album to have the album class|False
dumpalbumsortabledate|Show what is used for sorting by date in logs|False
showalbumpathsinlog|Show album path in logs|False
showartistid|Show artist id in artist|False
searchlimit|Max items to show when searching|50
artistsearchlimit|Max artists to show when searching|50
albumsearchlimit|Max albums to show when searching|50
songsearchlimit|Max songs to show when searching|100
itemsperpage|Items per page|20
maxadditionalartists|Max additional artists shown without creating a dedicated entry|25
maxartistsperpage|Artists per page|20
maxadditionalalbumartistsperpage|Max number of additional artists per page|10
dumpstreamingproperties|Dump streaming properties to log|False
appendcodecstoalbum|Show codec in album|False
appendrolestoartist|Append roles to artist|False
transcodecodec|Transcode codec to use|<< None >>
transcodemaxbitrate|Max bitrate to be used when transcoding|<< None >>
disablenavigablealbum|Disable navigability for albums|False
dumpexplicitstatus|Dump explicit status to logs|False
enableimagecaching|Enables the server to cache images locally|False
showmetaalbumpath|Add album paths to upmpd metadata|False
enablecachedimageagelimit|Enables check on age for cached images|False
cachedimagemaxagedays|If cache files are older than the specified max age, they are deleted on startup|60
skipuseragent|Skip specification of a custom user agent|False
useragent|User agent for api calls|upmpdcli
maxtracksfornodiscsplit|Maximum number of tracks, under this value the album will not be split to discs unless there are disc subtitles|60
verboselogging|General verbose logging|False
cachedartistlistcachetimeoutsec|Timeout for cached artist list|300
searchsizealbumlibrarymaintenance|Maximum number of albums to search in maintenance features|1000
enablemaintenancefeatures|Enable maintenance features|False
maintenancemaxalbumloadsize|Max number of albums to load for a single page in order to avoid timeouts|3000
genreviewsearchalbumsforcoverart|Search albums for cover art for genres view (it might be slow)|False
allowartistcoverart|Allow to use coverArt from subsonic api for artist art. Usually it's safe to enable. Can be slow on navidrome when spotify is integrated because of throttling|True
allowfavoritesforfrontpagetags|Allow to use favorites when searching images to apply to the initial view entries|False
allowshufflerandomalbumsforfrontpagetags|Allow to shuffle random albums when selecting image for initial view entries|True
defeatcoverarturl|Allows to entirely defeat loading of cover art|False
logwithtimestamp|Adds a timestamp to log entries|True
maxrandomsonglistsize|Max number of random songs to display|250
setalbumartistrolealbumartist|Enable set the role 'albumartist' in album|False
allowsongdidlalbumartist|Allow to add DIDL fragment for album artist in song|False
logintermediateurl|Display the intermediate track urls|False
enabletrackintermediateurl|Create intermediate track URLs that will be processed by the trackuri method|True
enablecoverartintermediateurl|Create intermediate cover art URLs that will be processed by the trackuri method|True
enablerandomid|Generate a random id on each identifier entry, might be useful with Linn Kazoo as this will defeat its excessive caching|False
preloadskipfirst|Set to 1 if you want to skip first iteration (useful when testing)|0
preloadmaxdeltasec|Preload data only if oldest update is before current time minus this delta|0
preloadintervalsec|Interval in seconds between preload iterations|10800
preloadverboselogging|Verbose logging while preloading|False
preloadartists|Preload artists at plugin startup time|True
preloadalbums|Preload albums at plugin startup time, requires preloadartists|True
preloadsongs|Preload songs at plugin startup time, requires preloadalbums|True
allowduplicatealbums|Show entries that will display albums with the same title and same title/version, if any|True
browsewithoutcache|Set value of no_cache when browsing the library|False
searchwithoutcache|Set value of no_cache when browsing search results|True
tracepersistenceoperations|Trace persistence operations|False
minimizeidentifierlength|Set value to true/1 in order to minimize the length of identifiers, this might solve issues with some Denon AVR, but will create lots of database entries. If disabled, the identifier strings might be a lot longer but no dedicated entries will be created on the database|True
purgeidentifiercache|Purge the identifier cache records created by id caching|False
executevacuum|Execute VACUUM on startup (reduce db size)|False
cachedrequesttimeoutsec|Timeout for cached requests in seconds|30
maxfavoritesongsperpage|Max favorite songs displayed as a list|250
maxfavoritesongcontainersperpage|Max favorite song containers per page|100
enablefavoritesongspaginatedview|Enable legacy view to show a paginated view of favorite songs, this one has the advantage to give easier access to related artist(s)|False
customheadersfilename|Location of a file with custom headers. Format should be same as an ENV file|<< None >>
redactcustomheaders|Redact custom headers if enabled|True
recentlyplayedsongsmaxsongs|Maximum number of recently played songs to show|100
recentlyplayedsongsmaxalbums|Maximum number of albums to be loaded in order to retrieve recently played songs|10
recentlyplayedsongsbacklogprocafterlastalbum|Allow backlog processing after last loaded album, can lead to slightly inaccurate in the final results if enabled|False
allowmixalbumversions|Allow to mix songs from multiple versions of the same album,  instead of presenting multiple versions|True
stripversionfromtitle|Strip album version from title|True
musicfolderid|Filter using the specified music folder id|<< None >>
allowartistduplicatealbumtitle|Add an entry which will display albums with the same title, if any|True
allowartistduplicatealbumtitleversion|Add an entry which will display albums with the same title and version, if any|True
enablealbumpropertykeylabelinitialf1|Enable the album property key label initial|False
enablealbumpropertykeylabelinitialf2|Enable the album property key label initial (first two)|False
enablealbumpropertykeylabelinitialf3|Enable the album property key label initial (first three)|False
enablealbumpropertykeyhascoverart|Enable the album property key 'Has Cover Art'|True
enablealbumpropertykeyhasmusicbrainz|Enable the album property key 'Has MusicBrainz'|True
preloadsearchsize|Search count during preload, defaults to 100|25
preloadlogeverynsearches|How often we want a feedback of what's loading|20
preloadyieldmillisec|How much to wait in order to allow the main thread and avoid those 'locked database' errors|10
databasetimeout|Specify the timeout for the database|30
databasebusytimeout|Specify the busy timeout for the database|30
enableselftesting|Enable automatic self testing (especially useful when developing)|0
mappingfilegroupings|Use a custom mapping file for groupings|<< None >>
mappingfilegenres|Use a custom mapping file for genres|<< None >>
mappingfilelabels|Use a custom mapping file for record labels|<< None >>
