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


import copy
from collections.abc import Callable
from enum import Enum, auto
from typing import Any, ClassVar, NamedTuple

import config
from audio_codec import LosslessStatus, ResolutionStatus


class KeySortType(Enum):
    KEY_SORT_TYPE_NONE = 0
    KEY_SORT_TYPE_STRING = 1
    KEY_SORT_TYPE_INTEGER = 2
    KEY_SORT_TYPE_OCCURRENCE = 3


class _KeySortModeData(NamedTuple):
    sort_type: KeySortType
    reverse: bool


class KeySortMode(Enum):
    SORT_NONE = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_NONE, reverse=False)
    SORT_DEFAULT = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_STRING, reverse=False)
    SORT_REVERSE = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_STRING, reverse=True)
    SORT_INTEGER = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_INTEGER, reverse=False)
    SORT_INTEGER_REVERSE = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_INTEGER, reverse=True)
    SORT_OCCURRENCE = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_OCCURRENCE, reverse=False)
    SORT_OCCURRENCE_REVERSE = _KeySortModeData(sort_type=KeySortType.KEY_SORT_TYPE_OCCURRENCE, reverse=True)

    @property
    def data(self) -> _KeySortModeData:
        return self.value


class _AlbumPropertyKeyData(NamedTuple):
    property_key: str | None = None
    display_value: str | None = None
    max_items: int = 100
    key_value_sort_mapper: Callable[[str], Any] | None = None
    key_value_formatter: Callable[[str], str | None] | None = None
    key_sort_mode: KeySortMode = KeySortMode.SORT_NONE
    hide_none: bool = False
    # generally hidden (but can be programmatically accessed, for example we do this for ARTIST_ID)
    hidden: bool = False
    # hidden in the initial page (the browser)
    hidden_initially: bool = False


class _BitDepthPropertyKeyHelper:

    _d: ClassVar[dict[str, str]] = {
            "0": "Lossy",
            "1": "DSD",
            "4": "4 bit",
            "8": "8 bit",
            "16": "16 bit",
            "24": "24 bit",
            "32": "32 bit"}

    @staticmethod
    def format_value(v: str | None) -> str | None:
        if not v:
            return None
        return _BitDepthPropertyKeyHelper._d.get(v, "")


class _ChannelCountPropertyKeyHelper:

    _d: ClassVar[dict[str, str]] = {
            "1": "Mono",
            "2": "Stereo"}

    @staticmethod
    def format_value(v: str) -> str | None:
        if not v:
            return None
        return _ChannelCountPropertyKeyHelper._d.get(v, f"{v} channels")


def _bit_depth_formatter(v: str) -> str | None:
    return _BitDepthPropertyKeyHelper.format_value(v)


def _channel_count_formatter(v: str) -> str | None:
    return _ChannelCountPropertyKeyHelper.format_value(v)


def _sampling_rate_formatter(v: str) -> str:
    # Convert input to float (handles strings and numbers)
    try:
        hz = float(v)
    except (ValueError, TypeError):
        return "Invalid Input"
    if hz >= 1_000_000:
        # Convert to MHz
        return f"{hz / 1_000_000:g}MHz"
    elif hz >= 1_000:
        # Convert to kHz
        return f"{hz / 1_000:g}kHz"
    else:
        # Keep as Hz
        return f"{hz:g}Hz"


class AlbumPropertyValueOccurrence(NamedTuple):
    property_value: str
    album_count: int
    is_missing_for_some: bool
    representative_album_id: str


class _ResolutionValueAndDesc(NamedTuple):
    value: int
    description: str

class _ResolutionPropertyKeyHelper:

    _d: ClassVar[dict[str, _ResolutionValueAndDesc]] = {
            ResolutionStatus.HIRES.value: _ResolutionValueAndDesc(2, "HiRes"),
            ResolutionStatus.STD.value: _ResolutionValueAndDesc(1, "Standard"),
            ResolutionStatus.LOW.value: _ResolutionValueAndDesc(0, "Low")}

    _fallback: _ResolutionValueAndDesc = _d[ResolutionStatus.LOW.value]

    @staticmethod
    def get_sort_value(v: str) -> int:
        return _ResolutionPropertyKeyHelper._d.get(v, _ResolutionPropertyKeyHelper._fallback).value

    @staticmethod
    def format_value(v: str) -> str:
        return _ResolutionPropertyKeyHelper._d.get(v, _ResolutionPropertyKeyHelper._fallback).description

# gives a value to the resolution status str
# so we can sort it more precisely
def _resolution_status_sort_mapper(v: str) -> int:
    return _ResolutionPropertyKeyHelper.get_sort_value(v)


def _resolution_status_formatter(v: str) -> str | None:
    return _ResolutionPropertyKeyHelper.format_value(v)


class _LosslessValueAndDesc(NamedTuple):
    value: int
    description: str


class _LosslessPropertyKeyHelper:

    _d: ClassVar[dict[str, _LosslessValueAndDesc]] = {
            LosslessStatus.LOSSLESS.value: _LosslessValueAndDesc(2, "Lossless"),
            LosslessStatus.MIXED.value: _LosslessValueAndDesc(1, "Mixed"),
            LosslessStatus.LOSSY.value: _LosslessValueAndDesc(0, "Lossy")}

    _fallback: _LosslessValueAndDesc = _d[LosslessStatus.LOSSY.value]

    @staticmethod
    def get_sort_value(v: str) -> int:
        return _LosslessPropertyKeyHelper._d.get(v, _LosslessPropertyKeyHelper._fallback).value

    @staticmethod
    def format_value(v: str) -> str:
        return _LosslessPropertyKeyHelper._d.get(v, _LosslessPropertyKeyHelper._fallback).description

# gives a value to the resolution status str
# so we can sort it more precisely
def _lossless_status_sort_mapper(v: str) -> int:
    return _LosslessPropertyKeyHelper.get_sort_value(v)


def _lossless_status_formatter(v: str) -> str | None:
    return _LosslessPropertyKeyHelper.format_value(v)


class AlbumPropertyKey(Enum):
    GENRE = _AlbumPropertyKeyData(display_value="Genre")
    MOOD = _AlbumPropertyKeyData(display_value="Mood")
    GROUPINGS = _AlbumPropertyKeyData(
        display_value="Grouping",
        key_sort_mode=KeySortMode.SORT_OCCURRENCE_REVERSE)
    LABEL_INITIAL_F1 = _AlbumPropertyKeyData(display_value="Label (First letter)")
    LABEL_INITIAL_F2 = _AlbumPropertyKeyData(display_value="Label (First two letters)")
    LABEL_INITIAL_F3 = _AlbumPropertyKeyData(display_value="Label (First three letters)")
    LABEL = _AlbumPropertyKeyData(
        display_value="Label",
        key_sort_mode=KeySortMode.SORT_OCCURRENCE_REVERSE)
    DECADE = _AlbumPropertyKeyData(display_value="Decade")
    YEAR = _AlbumPropertyKeyData(display_value="Year")
    ALBUM_ARTIST_WORD_INITIAL_F1 = _AlbumPropertyKeyData(display_value="Album Artist (word first)")
    ALBUM_ARTIST = _AlbumPropertyKeyData(display_value="Album Artist")
    ALBUM_ARTIST_ID = _AlbumPropertyKeyData(display_value="Album Artist (id)", hidden=True)
    ARTIST_WORD_INITIAL_F1 = _AlbumPropertyKeyData(display_value="Artist (word first)")
    ARTIST = _AlbumPropertyKeyData(display_value="Artist")
    ARTIST_ID = _AlbumPropertyKeyData(display_value="Artist (id)", hidden=True)
    ALBUM_VERSION = _AlbumPropertyKeyData(display_value="Album Version")
    ALBUM_MB_ID = _AlbumPropertyKeyData(display_value="MusicBrainz Id")
    ALBUM_TITLE = _AlbumPropertyKeyData(display_value="Album Title")
    ALBUM_TITLE_DURATION = _AlbumPropertyKeyData(display_value="Album Title [duration]")
    ALBUM_TITLE_TRACK_COUNT = _AlbumPropertyKeyData(display_value="Album Title [tracks]")
    ALBUM_TITLE_TRACK_COUNT_DURATION = _AlbumPropertyKeyData(display_value="Album Title [duration & tracks]")
    ALBUM_TITLE_TRACK_STRUCTURE_HASH = _AlbumPropertyKeyData(display_value="Album Title [structural hash]")
    CONTRIBUTOR_WORD_INITIAL_F1 = _AlbumPropertyKeyData(display_value="Contributor (word first)")
    CONTRIBUTOR = _AlbumPropertyKeyData(display_value="Contributor")
    CONTRIBUTOR_ID = _AlbumPropertyKeyData(display_value="Contributor (id)", hidden=True)
    RELEASE_TYPE = _AlbumPropertyKeyData(display_value="Release Type")
    LOSSLESS_STATUS = _AlbumPropertyKeyData(
        display_value="Compression Type",
        key_value_formatter=_lossless_status_formatter,
        key_sort_mode=KeySortMode.SORT_INTEGER_REVERSE,
        key_value_sort_mapper=_lossless_status_sort_mapper)
    RESOLUTION_STATUS = _AlbumPropertyKeyData(
        display_value="Resolution",
        key_value_formatter=_resolution_status_formatter,
        key_sort_mode=KeySortMode.SORT_INTEGER_REVERSE,
        key_value_sort_mapper=_resolution_status_sort_mapper)
    QUALITY_BADGE = _AlbumPropertyKeyData(
        display_value="Quality Badge",
        key_sort_mode=KeySortMode.SORT_OCCURRENCE_REVERSE,
        hidden_initially=True)
    SUFFIX = _AlbumPropertyKeyData(
        display_value="Suffix",
        key_sort_mode=KeySortMode.SORT_OCCURRENCE_REVERSE,
        hidden_initially=True)
    BIT_DEPTH = _AlbumPropertyKeyData(
        display_value="Bit Depth",
        key_value_formatter=_bit_depth_formatter,
        key_sort_mode=KeySortMode.SORT_INTEGER_REVERSE,
        hidden_initially=True)
    SAMPLING_RATE = _AlbumPropertyKeyData(
        display_value="Sampling Rate",
        key_value_formatter=_sampling_rate_formatter,
        key_sort_mode=KeySortMode.SORT_INTEGER_REVERSE,
        hidden_initially=True)
    CHANNEL_COUNT = _AlbumPropertyKeyData(
        display_value="Channel Count",
        key_sort_mode=KeySortMode.SORT_OCCURRENCE_REVERSE,
        key_value_formatter=_channel_count_formatter,
        hidden_initially=False)
    ALBUM_DIRECTORY_COUNT = _AlbumPropertyKeyData(
        display_value="Directory Count",
        key_sort_mode=KeySortMode.SORT_INTEGER_REVERSE,
        hidden_initially=False)
    HAS_MUSICBRAINZ = _AlbumPropertyKeyData(
        display_value="MusicBrainz Album Id",
        hidden=True)
    HAS_COVER_ART = _AlbumPropertyKeyData(
        display_value="Cover Art",
        hidden=True)

    @property
    def property_key(self) -> str:
        return self.value.property_key if self.value.property_key else self.name.lower()

    @property
    def property_key_raw(self) -> str:
        v: str = self.value.property_key if self.value.property_key else self.name.lower()
        return v.lower().replace("_", "")

    @property
    def display_value(self) -> str:
        return self.value.display_value if self.value.display_value else self.name

    @property
    def max_items(self) -> int:
        return self.value.max_items

    @property
    def key_sort_mode(self) -> KeySortMode:
        return self.value.key_sort_mode

    @property
    def key_value_formatter(self) -> Callable[[str], str | None] | None:
        return self.value.key_value_formatter

    @property
    def key_value_sort_mapper(self) -> Callable[[str], Any] | None:
        return self.value.key_value_sort_mapper

    @property
    def hide_none(self) -> bool:
        return self.value.hide_none

    @property
    def hidden(self) -> bool:
        return self.value.hidden

    @property
    def hidden_initially(self) -> bool:
        return self.value.hidden_initially

    def format_key_value(self, key_value: str) -> str | None:
        return key_value if self.value.key_value_formatter is None else self.value.key_value_formatter(key_value)

    def sort_key_values(self, value_occurrence_list: list[AlbumPropertyValueOccurrence]) -> list[AlbumPropertyValueOccurrence]:
        sort_mode: _KeySortModeData = self.key_sort_mode.data
        if KeySortType.KEY_SORT_TYPE_NONE == sort_mode.sort_type:
            # return as-is
            return value_occurrence_list
        v_occ_dict_by_value: dict[str, AlbumPropertyValueOccurrence] = {occ.property_value: occ for occ in value_occurrence_list}
        # key_value_list will be a list of tuples (two values)
        # first element of tuple is property_value itself
        # second element is the one that will be used by sorting anyway
        # second element is the album count if requested (KeySortType.KEY_SORT_TYPE_OCCURRENCE), or
        # second element is translated using key_value_sort_mapper if available
        # otherwise it's the same as the first element
        key_value_list: list[tuple[str, Any]] = [(
            occ.property_value,
            (occ.album_count if self.key_sort_mode.data.sort_type == KeySortType.KEY_SORT_TYPE_OCCURRENCE else
            (self.key_value_sort_mapper(occ.property_value) if self.key_value_sort_mapper else occ.property_value)))
            for occ in value_occurrence_list]
        # convert second element to int if requested, before sorting
        values: list[tuple[str, Any]] = copy.deepcopy(
            [(x[0], x[1]) for x in key_value_list]
            if sort_mode.sort_type == KeySortType.KEY_SORT_TYPE_STRING
            else [(x[0], int(x[1])) for x in key_value_list])
        # apply sorting
        values.sort(reverse=sort_mode.reverse, key=lambda x: x[1])
        return [v_occ_dict_by_value[str(x[0])] for x in values]


def get_album_property_key(property_key: str) -> AlbumPropertyKey | None:
    apk: AlbumPropertyKey
    for apk in AlbumPropertyKey:
        if property_key == apk.property_key:
            return apk
    # no match
    return None


class AlbumPropertyKeyValue(NamedTuple):
    key: str
    value: str | None


class AlbumPropertyKeyOccurrence(NamedTuple):
    property_key: str
    property_value_count: int
    is_missing_for_some: bool
    representative_album_id: str


def condition_list_contains_negative(condition_list: list[AlbumPropertyKeyValue], album_property_key: str) -> bool:
    curr: AlbumPropertyKeyValue
    for curr in condition_list if condition_list else []:
        if curr.key == album_property_key and curr.value is None:
            return True
    return False


def condition_list_positive_count(condition_list: list[AlbumPropertyKeyValue], album_property_key: str) -> int:
    cnt: int = 0
    curr: AlbumPropertyKeyValue
    for curr in condition_list if condition_list else []:
        if curr.key == album_property_key and curr.value is not None:
            cnt += 1
    return cnt


def condition_list_contains_positive(
        condition_list: list[AlbumPropertyKeyValue],
        album_property_key: str,
        album_property_value: str) -> bool:
    curr: AlbumPropertyKeyValue
    for curr in condition_list if condition_list else []:
        if curr.key == album_property_key and curr.value == album_property_value:
            return True
    return False


class AlbumPropertyKeyListReqOperator(Enum):
    REQ_AND = auto(),
    REQ_OR = auto()


class _AlbumPropertyKeySelectionRequirementData(NamedTuple):
    property_key: AlbumPropertyKey
    req_value_on_keys: list[AlbumPropertyKey]
    req_operator: AlbumPropertyKeyListReqOperator = AlbumPropertyKeyListReqOperator.REQ_AND


class AlbumPropertyKeySelectionRequirement(Enum):
    ALBUM_TITLE_REQUIRES_ARTIST = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_TITLE,
        req_value_on_keys=[
            AlbumPropertyKey.ALBUM_ARTIST,
            AlbumPropertyKey.ARTIST,
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST_ID],
        req_operator=AlbumPropertyKeyListReqOperator.REQ_OR)

    ALBUM_VERSION_REQUIRES_ARTIST = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_VERSION,
        req_value_on_keys=[
            AlbumPropertyKey.ALBUM_ARTIST,
            AlbumPropertyKey.ARTIST,
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST_ID],
        req_operator=AlbumPropertyKeyListReqOperator.REQ_OR)

    ALBUM_MB_ID_REQUIRES_ARTIST = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_MB_ID,
        req_value_on_keys=[
            AlbumPropertyKey.ALBUM_ARTIST,
            AlbumPropertyKey.ARTIST,
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST_ID],
        req_operator=AlbumPropertyKeyListReqOperator.REQ_OR)

    HAS_COVER_ART_REQUIRES_ARTIST = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.HAS_COVER_ART,
        req_value_on_keys=[
            AlbumPropertyKey.ALBUM_ARTIST,
            AlbumPropertyKey.ARTIST,
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST_ID],
        req_operator=AlbumPropertyKeyListReqOperator.REQ_OR)

    ALBUM_MB_ID_REQUIRES_TITLE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_MB_ID,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_TITLE])

    YEAR_REQUIRES_ARTIST_OR_DECADE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.YEAR,
        req_value_on_keys=[
            AlbumPropertyKey.ALBUM_ARTIST,
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST,
            AlbumPropertyKey.ARTIST_ID,
            AlbumPropertyKey.DECADE],
        req_operator=AlbumPropertyKeyListReqOperator.REQ_OR)

    ALBUM_TITLE_DURATION_REQUIRES_TITLE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_TITLE_DURATION,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_TITLE])

    ALBUM_TITLE_TRACK_COUNT_REQUIRES_TITLE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_TITLE_TRACK_COUNT,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_TITLE])

    ALBUM_TITLE_DURATION_TRACK_COUNT_REQUIRES_TITLE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_TITLE_TRACK_COUNT_DURATION,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_TITLE])

    ALBUM_TITLE_TRACK_STRUCTURE_HASH_REQUIRES_TITLE = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_TITLE_TRACK_STRUCTURE_HASH,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_TITLE])

    ALBUM_ARTIST_ID_REQUIRES = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ALBUM_ARTIST_ID,
        req_value_on_keys=[AlbumPropertyKey.ALBUM_ARTIST])

    ARTIST_ID_REQUIRES = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.ARTIST_ID,
        req_value_on_keys=[AlbumPropertyKey.ARTIST])

    CONTRIBUTOR_ID_REQUIRES = _AlbumPropertyKeySelectionRequirementData(
        property_key=AlbumPropertyKey.CONTRIBUTOR_ID,
        req_value_on_keys=[AlbumPropertyKey.CONTRIBUTOR])

    @property
    def property_key(self) -> AlbumPropertyKey:
        return self.value.property_key

    @property
    def req_value_on_keys(self) -> list[AlbumPropertyKey]:
        return self.value.req_value_on_keys

    @property
    def req_operator(self) -> AlbumPropertyKeyListReqOperator:
        return self.value.req_operator


def get_filtered_enabled_album_property_key_list(
        condition_list: list[AlbumPropertyKeyValue] | None = None,
        visible_only: bool = True,
        print_function: Callable[[str], None] | None = None) -> list[AlbumPropertyKey]:
    def do_print(msg: str):
        if print_function is not None:
            print_function(f"get_filtered_enabled_album_property_key_list {msg}")
    # start from the enabled keys (not all of the AlbumPropertyKey enumerated)
    key_list: tuple[AlbumPropertyKey, ...] = config.get_enabled_album_property_key_list()
    value_key_list: list[str] = [x.key for x in (condition_list if condition_list else [])]
    do_print(f"value_key_list = [{value_key_list}]")
    res: list[AlbumPropertyKey] = []
    # filter using requirements
    curr: AlbumPropertyKey
    for curr in key_list:
        filtered_out: bool = False
        # does the key have some requirements?
        curr_req: AlbumPropertyKeySelectionRequirement
        for curr_req in AlbumPropertyKeySelectionRequirement:
            # does it apply?
            if curr_req.property_key != curr:
                # no, move on
                continue
            do_print(f"[{curr.property_key}] processing requirement [{curr_req.name}] with operator [{curr_req.req_operator}]")
            req_list: list[AlbumPropertyKey] = curr_req.req_value_on_keys
            # and
            if AlbumPropertyKeyListReqOperator.REQ_AND == curr_req.req_operator:
                # all required must be set
                for req in req_list:
                    do_print(f"[{curr.property_key}] verifying [{req.property_key}] to be in [{value_key_list}] ...")
                    if not req.property_key in value_key_list:
                        do_print(f"[{curr.property_key}] requires [{req.property_key}] -> filtered out")
                        filtered_out = True
            # or
            elif AlbumPropertyKeyListReqOperator.REQ_OR == curr_req.req_operator:
                # at least one must be set
                at_least_one_set: bool = False
                for req in req_list:
                    do_print(f"[{curr.property_key}] verifying [{req.property_key}] to be in [{value_key_list}] ...")
                    if req.property_key in value_key_list:
                        do_print(f"[{curr.property_key}] requires [{req.property_key}] -> filtered in")
                        at_least_one_set = True
                        break
                filtered_out = not at_least_one_set
        if not filtered_out:
            res.append(curr)
    if visible_only:
        res = [x for x in res if not x.hidden]
    do_print(f"[{[x.property_key for x in key_list]}] -> [{[x.property_key for x in res]}]")
    return res
