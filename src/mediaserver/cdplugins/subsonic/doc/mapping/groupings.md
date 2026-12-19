# Grouping Mapping

## Keys

Each of the keys of this sample file refer to a `grouping` value, and the key itself is used as that grouping value unless the entry defines its own `value` element.
The `value` element can be either a single string or a list of strings; when it is a list, the `set` and `unset` actions of the entry are applied to every listed value.
Values are trimmed, and empty values are ignored.

## Remove unwanted grouping

You might have some files tagged with something not appropriate in the `grouping` tag.
In my case, I had some files with something wrong in the grouping tags, such as a genre, say `Pop`.
In order to fix this, you can create an entry with a `value` element holding the unwanted value, and tell the mapper to delete that `grouping` unconditionally.
To remove several groupings in one go, set `value` to a list of strings, as in the `Remove unwanted groupings` entry of the sample below.

## Match criterias and assign a grouping

Create the desired entry, in the following example it's "Greatest Hits".
Decide if you want to `set` or `unset` that grouping. In the example we are setting that grouping value.
Create a dictionary named `album_by_mbid` and put a new dictionary inside. The key is a reminder for yourself, the second is the musicbrainz id of the album that you want to belong to that grouping.
Also, you can define multiple criteria, using `album_name`, `album_version`, `album_label` or `album_comment`, using matchers `startswith`, `endswith`, `contains`.
The examples set `Remaster` when an album contains/starts with/ends with the `Remaster` string, case insensitively.
Same when `Remaster` is in `album_version`.
Another similar entry does the thing for the `Remix` grouping.

## Match criteria

A `match` entry is a dictionary with the following elements.

- `what`: a list of album properties to check, each one evaluated independently. Supported values are `album_name` (the album title), `album_version`, `album_label` (the album's record labels, each one evaluated independently), `album_comment` and `album_path` (the album's directories, each one evaluated independently). `album_comment` and `album_path` require the album metadata to be available.
- `value`: the string to look for in the selected property. It can also be a list of strings, in which case the entry matches as soon as any of the listed values matches.
- `match_mode`: a list of matchers to apply. The entry matches as soon as any of the listed matchers succeeds. Supported matchers:
  - `startswith`: the property starts with `value`.
  - `startswith_notequal`: the property starts with `value`, but is not exactly equal to it.
  - `endswith`: the property ends with `value`.
  - `endswith_notequal`: the property ends with `value`, but is not exactly equal to it.
  - `contains`: the property contains `value` anywhere.
  - `contains_notequal`: the property contains `value`, but is not exactly equal to it.
  - `contains_as_wordset`: `value` appears in the property as a whole phrase, i.e. bounded by word separators.
- `case_sensitive`: when `false` (the default), all comparisons are case insensitive.

Multiple `what` values, multiple `value` strings inside one entry and multiple `match_mode` matchers inside one entry, as well as multiple `match` entries, are combined with a logical OR: the action is applied when any combination of them matches.
Because the combination is an OR, a `match` entry cannot express that two different values must both match: use two separate `match` entries for that.

Entries are processed in this order: `album_by_mbid` mappings first (this requires the album to have a musicbrainz id), then the `match` entries under `set`, then those under `unset`. The resulting list of groupings is deduplicated.

## Multiple grouping values in one entry

When the same rule should apply to more than one grouping, use a list of strings for the entry's `value`.
All actions of the entry (`unconditionally`, `album_by_mbid` and `match`) then operate on every value in the list.
For example, this entry removes `Pop` and `Rock` from every album:

```json
"Remove Pop and Rock": {
    "value": [
        "Pop",
        "Rock"
    ],
    "unset": {
        "unconditionally": true
    }
}
```

The `value` of a `match` entry accepts a list of strings too, but with a different meaning: the entry matches when **any** of the listed values matches, and the action is then applied to the whole entry's `value` list.
For example, this entry sets the `Remaster` grouping when the album title contains either `Remastered` or `Remaster`:

```json
"Remaster": {
    "value": "Remaster",
    "set": {
        "match": [
            {
                "what": [
                    "album_name"
                ],
                "value": [
                    "Remastered",
                    "Remaster"
                ],
                "match_mode": [
                    "contains"
                ],
                "case_sensitive": false
            }
        ]
    }
}
```

## Sample configuration file

Remember to set your specific musicbrainz id values.
The following is just an example.

```json
{
    "Remove unwanted groupings": {
        "value": [
            "Pop",
            "Rock",
            "Techno",
            "HiRes"
        ],
        "unset": {
            "unconditionally": true
        }
    },
    "Set Greatest Hits": {
        "value": "Greatest Hits",
        "set": {
            "album_by_mbid": {
                "Some album by certain artist #18": "some-mb-id #18",
                "Some album by certain artist #17": "some-mb-id #17",
                "Some album by certain artist #16": "some-mb-id #16",
                "Some album by certain artist #15": "some-mb-id #15"
            },
            "match": [
                {
                    "what": [
                      "album_name"
                    ],
                    "value": "Greatest Hits",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    },
    "Set Essential": {
        "value": "Essential",
        "set": {
            "album_by_mbid": {
                "Some album by certain artist #14": "some-mb-id #14"
            },
            "match": [
                {
                    "what": [
                      "album_name"
                    ],
                    "value": "Essential",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    },
    "Set Remix": {
        "value": "Remix",
        "set": {
            "match": [
                {
                    "what": [
                      "album_name",
                      "album_version"
                    ],
                    "value": "Remix",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    },
    "Set Remaster": {
        "value": "Remaster",
        "set": {
            "match": [
                {
                    "what": [
                      "album_name",
                      "album_version"
                    ],
                    "value": "Remaster",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    },
    "Set or unset HDCD": {
        "value": "HDCD",
        "set": {
            "album_by_mbid": {
                "Some album by certain artist #6": "some-mb-id #6",
                "Some album by certain artist #7": "some-mb-id #7",
                "Some album by certain artist #8": "some-mb-id #8"
            }
        },
        "unset": {
            "album_by_mbid": {
                "Some album by certain artist #9": "some-mb-id #09",
                "Some album by certain artist #10": "some-mb-id #10",
                "Some album by certain artist #11": "some-mb-id #11",
                "Some album by certain artist #12": "some-mb-id #12",
                "Some album by certain artist #13": "some-mb-id #13"
            }
        }
    },
    "Remove Album as grouping": {
        "value": "Album",
        "unset": {
            "album_by_mbid": {
                "Some album by certain artist #3": "some-mb-id #3",
                "Some album by certain artist #4": "some-mb-id #4",
                "Some album by certain artist #5": "some-mb-id #5"
            }
        }
    },
    "Remove Bonus Disc as Grouping": {
        "value": "Bonus Disc",
        "unset": {
            "album_by_mbid": {
                "Some album by certain artist #3": "some-mb-id #3"
            }
        }
    },
    "Set Album with Bonus Disc": {
        "value": "Album with Bonus Disc",
        "set": {
            "album_by_mbid": {
                "Some album by certain artist #3": "some-mb-id #3"
            }
        }
    },
    "Remove Alternatif et Indé": {
        "value": "Alternatif et Indé",
        "unset": {
            "album_by_mbid": {
                "Some album by certain artist #1": "some-mb-id-1",
                "Some album by certain artist #1": "some-mb-id-2"
            }
        }
    },
    "Set Audio Fidelity": {
        "value": "Audio Fidelity",
        "set": {
            "match": [
                {
                    "what": [
                      "album_name",
                      "album_version",
                      "album_label"
                    ],
                    "value": "Audio Fidelity",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    }
}
```
