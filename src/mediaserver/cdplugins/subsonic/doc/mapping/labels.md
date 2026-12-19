# Label Mapping

## Keys

This mapping file is enabled with the `mappingfilelabels` configuration parameter.
Each of the keys of this sample file is only a reminder for yourself: unlike the groupings mapping, the key is **not** used as a label value.
Every entry must therefore define its own `value` element; an entry without `value` is ignored.
The `value` element can be either a single string or a list of strings; when it is a list, the `set` and `unset` actions of the entry are applied to every listed value.
Values are trimmed, and empty values are ignored.

## Match criterias and assign a label

Create the desired entry and decide if you want to `set` or `unset` a label.
In the example below, the entry `Set Verve` adds the `Verve` label when the album has a record label containing `Verve Records`, and removes the raw `Verve Records` label in the same pass.
Create a dictionary inside `set` (or `unset`) named `match` holding a list of match criteria.
The supported properties for `what` are `album_name` (the album title), `album_version` and `album_label` (the album's record labels, each one evaluated independently).
`album_comment` and `album_path` are not supported for labels, because label mapping does not have access to the album metadata.
The `album_label` property is compared against the record labels as returned by the server, before any mapping is applied, so a rule never matches on a value produced by the mapping itself.

The examples set `Remaster` when an album contains/starts with/ends with the `Remaster` string, case insensitively.
Same when `Remaster` is in `album_version`.
Another similar entry does the thing for the `Remix` label.

## Match criteria

A `match` entry is a dictionary with the following elements.

- `what`: a list of album properties to check, each one evaluated independently. Supported values are `album_name` (the album title), `album_version` and `album_label`.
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

Entries are processed in the order they appear in the file. For each entry the `set` matches are evaluated first, then the `unset` matches. The resulting list of labels is deduplicated and sorted.

## Multiple label values in one entry

When the same rule should apply to more than one label, use a list of strings for the entry's `value`.
All actions of the entry then operate on every value in the list.
For example, this entry removes the `Unknown` and `None` labels from every album carrying one of them:

```json
"Remove unknown labels": {
    "value": [
        "Unknown",
        "None"
    ],
    "unset": {
        "match": [
            {
                "what": [
                  "album_label"
                ],
                "value": [
                    "Unknown",
                    "None"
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

The `value` list of a `match` entry has a different meaning from the entry's top-level `value` list: the match succeeds when **any** of the listed strings is found, and the entry's `set` or `unset` action is then applied to the whole top-level `value` list.
In the example above, matching `Unknown` removes both `Unknown` and `None` (the latter is simply not present); matching `None` does the same.
If you need different actions per matched string, use one entry per string instead.

## Sample configuration file

Remember to set your specific label names, album names etc.
The following is just an example.

```json
{
    "Remove unknown labels": {
        "value": [
            "Unknown",
            "None"
        ],
        "unset": {
            "match": [
                {
                    "what": [
                      "album_label"
                    ],
                    "value": [
                        "Unknown",
                        "None"
                    ],
                    "match_mode": [
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    },
    "Set Verve": {
        "value": "Verve",
        "set": {
            "match": [
                {
                    "what": [
                      "album_label"
                    ],
                    "value": "Verve Records",
                    "match_mode": [
                        "startswith",
                        "endswith",
                        "contains"
                    ],
                    "case_sensitive": false
                }
            ]
        },
        "unset": {
            "match": [
                {
                    "what": [
                      "album_label"
                    ],
                    "value": "Verve Records",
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
    "Set Columbia": {
        "value": "Columbia",
        "set": {
            "match": [
                {
                    "what": [
                      "album_label"
                    ],
                    "value": "Columbia",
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
    "Set Soundtrack": {
        "value": [
            "Soundtrack",
            "Original Soundtrack"
        ],
        "set": {
            "match": [
                {
                    "what": [
                      "album_name"
                    ],
                    "value": "OST",
                    "match_mode": [
                        "contains_as_wordset"
                    ],
                    "case_sensitive": false
                }
            ]
        }
    }
}
```
