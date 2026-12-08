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
from typing import Any

from auto_reload_json import ThrottledAutoReloadJson

import config
import constants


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
    value: str
    match_mode_list: list[MatchMode] = field(default_factory=lambda: [MatchMode.CONTAINS])
    case_sensitive: bool = False

    def evaluate(self, against: str) -> bool:
        if not against or len(against) == 0:
            return False
        match_value: str = self.value
        match_against: str = against
        match_mode_list: list[MatchMode] = self.match_mode_list
        # match_value must be set
        if match_value and len(match_value.strip()) > 0:
            # lowercase if needed
            if not self.case_sensitive:
                match_value = match_value.strip().lower()
                match_against = match_against.strip().lower()
            # apply criteria
            if ((MatchMode.STARTS_WITH in match_mode_list and match_against.startswith(match_value))
                or (MatchMode.ENDS_WITH in match_mode_list and match_against.endswith(match_value))
                or (MatchMode.CONTAINS in match_mode_list and match_value in match_against)
                or (MatchMode.STARTS_WITH_NOT_EQUAL in match_mode_list and (match_against.startswith(match_value) and match_against != match_value))
                or (MatchMode.ENDS_WITH_NOT_EQUAL in match_mode_list and (match_against.endswith(match_value) and match_against != match_value))
                or (MatchMode.CONTAINS_NOT_EQUAL in match_mode_list and (match_value in match_against and match_against != match_value))):
                # matches!
                return True
            # word set?
            if MatchMode.CONTAINS_AS_WORD_SET in match_mode_list and _matches_whole_phrase(
                    target=match_against,
                    search_term=match_value,
                    case_sensitive=self.case_sensitive):
                return True
        return False


def _matches_whole_phrase(target: str, search_term: str, case_sensitive: bool = True) -> bool:
    flags: int = 0 if case_sensitive else re.IGNORECASE
    pattern_str: str = r"\b" + re.escape(search_term) + r"\b"
    pattern: re.Pattern[str] = re.compile(pattern_str, flags)
    return bool(pattern.search(target))


def to_match(mapping_dict: dict[str, Any]) -> Match | None:
    # return none if invalid
    if not isinstance(mapping_dict, dict):
        return None
    what_raw: Any | None = mapping_dict.get("what", None)
    if what_raw is None:
        return None
    # what can be a string or a list of strings
    what: list[str] = []
    if isinstance(what_raw, str):
        if len(what_raw) > 0:
            what.append(what_raw)
    elif isinstance(what_raw, list):
        # it's a list, let's get those strings
        w: Any
        for w in what_raw:
            if isinstance(w, str) and len(w) > 0:
                what.append(w)
    if len(what) == 0:
        return None
    value_raw: Any = mapping_dict.get("value", "")
    if not isinstance(value_raw, str):
        return None
    value: str = value_raw.strip()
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

    @property
    def groupings_mapping(self) -> dict[str, Any]:
        return _as_dict(self._groupings_loader.get()) if self._groupings_loader else {}

    @property
    def genres_mapping(self) -> dict[str, Any]:
        return _as_dict(self._genres_loader.get()) if self._genres_loader else {}

    @property
    def labels_mapping(self) -> dict[str, Any]:
        return _as_dict(self._labels_loader.get()) if self._labels_loader else {}


# unique instance of MappingManager to be used throughout the application
mapping_manager = MappingManager()