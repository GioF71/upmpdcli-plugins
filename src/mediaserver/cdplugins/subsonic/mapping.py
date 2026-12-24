# Copyright (C) 2026 Giovanni Fulco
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

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, NamedTuple

from auto_reload_json import ThrottledAutoReloadJson

import config
import constants
from msgproc_provider import msgproc


class MatchMode(Enum):
    STARTS_WITH = "startswith"
    STARTS_WITH_NOT_EQUAL = "startswith_notequal"
    ENDS_WITH = "endswith"
    ENDS_WITH_NOT_EQUAL = "endswith_notequal"
    CONTAINS = "contains"
    CONTAINS_NOT_EQUAL = "contains_notequal"
    CONTAINS_AS_WORD_SET = "contains_as_wordset"

_VALID_MATCH_MODES: set[str] = {mode.value for mode in MatchMode}


def _as_dict(value: Any) -> dict[str, Any]:
    """Returns value if it is a dict, otherwise an empty dict.

    Mapping files are user-edited: a valid JSON document can still have the
    wrong shape. These helpers let callers ignore malformed entries instead of
    raising AttributeError/TypeError and breaking album browsing.
    """
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    """Returns value if it is a list, otherwise an empty list."""
    return value if isinstance(value, list) else []


def _as_str_list(value: Any) -> list[str]:
    """Returns a list of non-empty strings from a string, a list or anything else."""
    if isinstance(value, str):
        stripped: str = value.strip()
        return [stripped] if len(stripped) > 0 else []
    if isinstance(value, list):
        res: list[str] = []
        for item in value:
            # allow str and int, ignore nested structures
            if isinstance(item, (str, int)):
                stripped = str(item).strip()
                if len(stripped) > 0:
                    res.append(stripped)
        return res
    return []


@dataclass
class Match:
    what: list[str]
    value: list[str]
    match_mode_list: list[MatchMode] = field(default_factory=lambda: [MatchMode.CONTAINS])
    case_sensitive: bool = False

    def evaluate(self, against: str) -> bool:
        if not against or len(against) == 0:
            return False
        match_against: str = against if self.case_sensitive else against.strip().lower()
        match_value: str
        for raw_value in self.value:
            # match_value must be set
            match_value = raw_value if self.case_sensitive else raw_value.strip().lower()
            if not match_value:
                continue
            # apply criteria
            if ((MatchMode.STARTS_WITH in self.match_mode_list and match_against.startswith(match_value))
                or (MatchMode.ENDS_WITH in self.match_mode_list and match_against.endswith(match_value))
                or (MatchMode.CONTAINS in self.match_mode_list and match_value in match_against)
                or (MatchMode.STARTS_WITH_NOT_EQUAL in self.match_mode_list and (match_against.startswith(match_value) and match_against != match_value))
                or (MatchMode.ENDS_WITH_NOT_EQUAL in self.match_mode_list and (match_against.endswith(match_value) and match_against != match_value))
                or (MatchMode.CONTAINS_NOT_EQUAL in self.match_mode_list and (match_value in match_against and match_against != match_value))):
                # matches!
                return True
            # word set?
            if MatchMode.CONTAINS_AS_WORD_SET in self.match_mode_list and _matches_whole_phrase(
                    target=match_against,
                    search_term=match_value,
                    case_sensitive=self.case_sensitive):
                return True
        return False


_whole_phrase_pattern_cache: dict[tuple[str, bool], re.Pattern[str]] = {}
_match_cache: dict[int, tuple[dict[str, Any], Match | None]] = {}


def clear_match_cache() -> None:
    _match_cache.clear()
    _whole_phrase_pattern_cache.clear()


def _matches_whole_phrase(target: str, search_term: str, case_sensitive: bool = True) -> bool:
    key: tuple[str, bool] = (search_term, case_sensitive)
    pattern: re.Pattern[str] | None = _whole_phrase_pattern_cache.get(key)
    if pattern is None:
        flags: int = 0 if case_sensitive else re.IGNORECASE
        pattern_str: str = r"\b" + re.escape(search_term) + r"\b"
        pattern = re.compile(pattern_str, flags)
        _whole_phrase_pattern_cache[key] = pattern
    return bool(pattern.search(target))


def to_match(mapping_dict: dict[str, Any]) -> Match | None:
    # return none if invalid
    if not isinstance(mapping_dict, dict):
        return None
    cache_key: int = id(mapping_dict)
    cached: tuple[dict[str, Any], Match | None] | None = _match_cache.get(cache_key)
    if cached is not None and cached[0] is mapping_dict:
        return cached[1]
    result: Match | None = __to_match_uncached(mapping_dict)
    _match_cache[cache_key] = (mapping_dict, result)
    return result


def __to_match_uncached(mapping_dict: dict[str, Any]) -> Match | None:
    what: list[str] = _as_str_list(mapping_dict.get("what", None))
    if len(what) == 0:
        return None
    # value can be a string or a list of strings
    value: list[str] = _as_str_list(mapping_dict.get("value", None))
    if len(value) == 0:
        return None
    match_mode_raw: Any = mapping_dict.get("match_mode", None)
    if not isinstance(match_mode_raw, list) or len(match_mode_raw) == 0:
        return None
    match_mode_list: list[str] = []
    mm: Any
    for mm in match_mode_raw:
        if not isinstance(mm, str) or len(mm) == 0 or mm not in _VALID_MATCH_MODES:
            return None
        match_mode_list.append(mm)
    case_sensitive: bool = mapping_dict.get("case_sensitive", False)
    # good to go
    return Match(
        what=what,
        value=value,
        match_mode_list=[MatchMode(x) for x in match_mode_list],
        case_sensitive=case_sensitive)


class Verb(Enum):
    SET = "set"
    UNSET = "unset"


class CompiledLabelEntry(NamedTuple):
    key_values: list[str]
    set_matches: list[Match]
    unset_matches: list[Match]


class CompiledGroupingEntry(NamedTuple):
    key_values: list[str]
    remove_unconditionally: bool
    set_album_by_mbid_values: tuple[Any, ...]
    unset_album_by_mbid_values: tuple[Any, ...]


class CompiledGroupingsMapping(NamedTuple):
    first_entries: list[CompiledGroupingEntry]
    match_rules: list[tuple[list[str], Verb, Match]]


class CompiledGenresMapping(NamedTuple):
    # artist -> (to_set, to_unset)
    by_album_artist: dict[str, tuple[list[str], list[str]]]
    # mb_id -> ordered list of (to_set, to_unset)
    by_album_mb_id: dict[str, list[tuple[list[str], list[str]]]]
    by_artist_mb_id: dict[str, list[tuple[list[str], list[str]]]]


def _value_list_from_entry(
        entry: dict[str, Any],
        default_single_value: str | None = None) -> list[str]:
    if "value" not in entry:
        if default_single_value is None or len(default_single_value) == 0:
            return []
        return [default_single_value]
    return _as_str_list(entry.get("value", None))


def _compile_match_list(match_list: list[Any]) -> list[Match]:
    res: list[Match] = []
    raw_match: Any
    for raw_match in match_list:
        match_obj: Match | None = to_match(mapping_dict=raw_match)
        if match_obj is None:
            msgproc.log(f"_apply_match cannot convert [{raw_match}]")
            continue
        res.append(match_obj)
    return res


def _compile_labels_mapping(mapping_dict: dict[str, Any]) -> list[CompiledLabelEntry]:
    res: list[CompiledLabelEntry] = []
    raw_curr_dict: Any
    for raw_curr_dict in mapping_dict.values():
        curr_dict: dict[str, Any] = _as_dict(raw_curr_dict)
        key_values: list[str] = _value_list_from_entry(curr_dict)
        set_section: dict[str, Any] = _as_dict(curr_dict.get(Verb.SET.value, {}))
        unset_section: dict[str, Any] = _as_dict(curr_dict.get(Verb.UNSET.value, {}))
        res.append(CompiledLabelEntry(
            key_values=key_values,
            set_matches=_compile_match_list(_as_list(set_section.get("match", []))),
            unset_matches=_compile_match_list(_as_list(unset_section.get("match", [])))))
    return res


def _compile_set_unset_lists(entry: dict[str, Any]) -> tuple[list[str], list[str]]:
    return (
        _as_str_list(entry.get(Verb.SET.value, [])),
        _as_str_list(entry.get(Verb.UNSET.value, [])))


def _compile_genre_id_section(
        mapping_dict: dict[str, Any],
        section_key: str) -> dict[str, list[tuple[list[str], list[str]]]]:
    section: dict[str, Any] = _as_dict(mapping_dict.get(section_key, {}))
    res: dict[str, list[tuple[list[str], list[str]]]] = {}
    v: Any
    for v in section.values():
        entry: dict[str, Any] = _as_dict(v)
        curr_id: Any = entry.get("musicbrainz_id", None)
        if not curr_id:
            continue
        to_set: list[str]
        to_unset: list[str]
        to_set, to_unset = _compile_set_unset_lists(entry)
        res.setdefault(curr_id, []).append((to_set, to_unset))
    return res


def _compile_genres_mapping(mapping_dict: dict[str, Any]) -> CompiledGenresMapping:
    by_album_artist_raw: dict[str, Any] = _as_dict(mapping_dict.get("by_album_artist", {}))
    by_album_artist: dict[str, tuple[list[str], list[str]]] = {}
    artist_name: Any
    raw_artist_entry: Any
    for artist_name, raw_artist_entry in by_album_artist_raw.items():
        by_album_artist[artist_name] = _compile_set_unset_lists(_as_dict(raw_artist_entry))
    return CompiledGenresMapping(
        by_album_artist=by_album_artist,
        by_album_mb_id=_compile_genre_id_section(mapping_dict, "by_album_mb_id"),
        by_artist_mb_id=_compile_genre_id_section(mapping_dict, "by_artist_mb_id"))


def _compile_groupings_mapping(mapping_dict: dict[str, Any]) -> CompiledGroupingsMapping:
    first_entries: list[CompiledGroupingEntry] = []
    match_rules: list[tuple[list[str], Verb, Match]] = []
    k: str
    raw_curr_dict: Any
    for k, raw_curr_dict in mapping_dict.items():
        curr_dict: dict[str, Any] = _as_dict(raw_curr_dict)
        key_values: list[str] = _value_list_from_entry(curr_dict, default_single_value=k)
        set_section: dict[str, Any] = _as_dict(curr_dict.get(Verb.SET.value, {}))
        unset_section: dict[str, Any] = _as_dict(curr_dict.get(Verb.UNSET.value, {}))
        first_entries.append(CompiledGroupingEntry(
            key_values=key_values,
            remove_unconditionally=bool(unset_section.get("unconditionally", False)),
            set_album_by_mbid_values=tuple(_as_dict(set_section.get("album_by_mbid", {})).values()),
            unset_album_by_mbid_values=tuple(_as_dict(unset_section.get("album_by_mbid", {})).values())))
        match: Match
        for match in _compile_match_list(_as_list(set_section.get("match", []))):
            match_rules.append((key_values, Verb.SET, match))
        for match in _compile_match_list(_as_list(unset_section.get("match", []))):
            match_rules.append((key_values, Verb.UNSET, match))
    return CompiledGroupingsMapping(first_entries=first_entries, match_rules=match_rules)


class MappingManager:
    """Manages the mapping of identifiers to their corresponding values."""

    def __init__(self):
        self.mapping = {}
        mapping_file_groupings: str | None = config.get_config_param_as_str(constants.ConfigParam.MAPPING_FILE_GROUPINGS)
        self._groupings_loader: ThrottledAutoReloadJson | None = ThrottledAutoReloadJson(file_path=mapping_file_groupings) if mapping_file_groupings else None
        mapping_file_genres: str | None = config.get_config_param_as_str(constants.ConfigParam.MAPPING_FILE_GENRES)
        self._genres_loader: ThrottledAutoReloadJson | None = ThrottledAutoReloadJson(file_path=mapping_file_genres) if mapping_file_genres else None
        mapping_file_labels: str | None = config.get_config_param_as_str(constants.ConfigParam.MAPPING_FILE_LABELS)
        self._labels_loader: ThrottledAutoReloadJson | None = ThrottledAutoReloadJson(file_path=mapping_file_labels) if mapping_file_labels else None
        self._loader_generations: dict[str, int] = {}
        self._compiled_mappings: dict[str, tuple[int, Any]] = {}

    def __get_mapping(self, name: str, loader: ThrottledAutoReloadJson | None) -> dict[str, Any]:
        if loader is None:
            return {}
        data: dict[str, Any] = _as_dict(loader.get())
        generation: int = loader.generation
        previous_generation: int | None = self._loader_generations.get(name)
        if previous_generation is not None and previous_generation != generation:
            clear_match_cache()
        self._loader_generations[name] = generation
        return data

    @property
    def groupings_mapping(self) -> dict[str, Any]:
        return self.__get_mapping("groupings", self._groupings_loader)

    @property
    def genres_mapping(self) -> dict[str, Any]:
        return self.__get_mapping("genres", self._genres_loader)

    @property
    def labels_mapping(self) -> dict[str, Any]:
        return self.__get_mapping("labels", self._labels_loader)

    def __get_compiled_mapping(
            self,
            name: str,
            loader: ThrottledAutoReloadJson | None,
            raw_mapping: dict[str, Any],
            compiler: Any) -> Any:
        generation: int = loader.generation if loader is not None else 0
        cached: tuple[int, Any] | None = self._compiled_mappings.get(name)
        if cached is None or cached[0] != generation:
            compiled: Any = compiler(raw_mapping)
            cached = (generation, compiled)
            self._compiled_mappings[name] = cached
        return cached[1]

    @property
    def compiled_groupings_mapping(self) -> CompiledGroupingsMapping:
        raw_mapping: dict[str, Any] = self.groupings_mapping
        return self.__get_compiled_mapping(
            "groupings",
            self._groupings_loader,
            raw_mapping,
            _compile_groupings_mapping)

    @property
    def compiled_genres_mapping(self) -> CompiledGenresMapping:
        raw_mapping: dict[str, Any] = self.genres_mapping
        return self.__get_compiled_mapping(
            "genres",
            self._genres_loader,
            raw_mapping,
            _compile_genres_mapping)

    @property
    def compiled_labels_mapping(self) -> list[CompiledLabelEntry]:
        raw_mapping: dict[str, Any] = self.labels_mapping
        return self.__get_compiled_mapping(
            "labels",
            self._labels_loader,
            raw_mapping,
            _compile_labels_mapping)


# unique instance of MappingManager to be used throughout the application
mapping_manager = MappingManager()