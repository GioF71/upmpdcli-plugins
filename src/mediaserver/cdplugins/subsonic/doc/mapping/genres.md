# Genre Mapping

## Apply changes by album artist

Enter a section named `by_album_artist` in the json file as a dictionary.
Then create a entry for each album artist you want to configure.
In the dictionary dedicated to the artist, you can create the `set` and `unset` dictionaries.
Put genres to add in `set` and genres to remove in `unset`. In the example below, we would determine that any album by `Pink Floyd` has the `Progressive Rock`, `Psychedelic Rock` genres, and that the genre `Pop` would be removed. So you can do these configuration instead (or just before) mass-tagging your files.
You can also enter a section named `by_album_mb_id` in the json file as a dictionary.
Inside this dictionary, you can place another dictionary containing key names of your choice (a reminder to understand what does the musicbrainz_id refers to, possibly), then inside another dictionary, add the `musicbrainz_id` key with its actual, musicbrainz id, then open the usual `set` and/or `unset` entries to be associated to a list of genres to add and/or remove.
A section named `by_artist_mb_id` works the same way, but matches the album artist's musicbrainz id instead of the album's.
The sections are applied in the order `by_album_artist`, `by_album_mb_id`, `by_artist_mb_id`, and the resulting list of genres is deduplicated and sorted.

## Sample configuration file

Remember to set your specific Genres, Artist names etc.
The following is just an example.

```json
{
    "by_album_mb_id": {
        "some-title-1 by some-artist-1": {
            "musicbrainz_id": "some-mb-id",
            "set": [
                "Pop",
                "R&B",
                "Dance-Pop",
                "Funk"
            ],
            "unset": [
                "Classical",
                "Rock"
            ]
        }
    },
    "by_artist_mb_id": {
        "some-artist-1": {
            "musicbrainz_id": "some-artist-mb-id",
            "set": [
                "Progressive Rock"
            ],
            "unset": [
                "Pop"
            ]
        }
    },
    "by_album_artist": {
        "Pink Floyd": {
            "set": [
                "Progressive Rock",
                "Psychedelic Rock"
            ],
            "unset": [
                "Pop"
            ]
        },
        "Jefferson Airplane": {
            "set": [
                "Psychedelic Rock",
                "Acid Rock",
                "Folk Rock"
            ]
        },
        "The Doors": {
            "set": [
                "Psychedelic Rock",
                "Blues Rock",
                "Acid Rock"
            ]
        },
        "London Grammar": {
            "set": [
                "Indie Pop",
                "Trip-Hop",
                "Art Pop",
                "ElectroPop",
                "Ambient Pop",
                "Dream Pop"
            ]
        },
        "Creedence Clearwater Revival": {
            "set": [
                "Americana",
                "Roots Rock",
                "Swamp Rock",
                "Country Rock",
                "Folk Rock",
                "Heartland Rock",
                "Classic Rock",
                "Southern Rock"
            ]
        },
        "Creedence Clearwater Revisited": {
            "set": [
                "Americana",
                "Roots Rock",
                "Swamp Rock",
                "Country Rock",
                "Folk Rock",
                "Heartland Rock",
                "Classic Rock",
                "Southern Rock",
                "Tribute Band",
                "Cover Band"
            ]
        }
    }
}
```
