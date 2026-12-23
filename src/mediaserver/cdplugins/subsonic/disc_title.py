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

from typing import NamedTuple


class DiscTitle(NamedTuple):
    disc_num: int
    title: str
    has_title: bool


def disc_list_equals(
        first: list[DiscTitle] | None,
        second: list[DiscTitle] | None) -> bool:
    if first is second:
        return True
    first_v: list[DiscTitle] = first if first else []
    second_v: list[DiscTitle] = second if second else []
    first_len: int = len(first_v)
    second_len: int = len(second_v)
    if first_len == 0 and second_len == 0:
        return True
    if first_len != second_len:
        return False
    first_set: set[tuple[int, str]] = {(x.disc_num, x.title) for x in first_v}
    second_set: set[tuple[int, str]] = {(x.disc_num, x.title) for x in second_v}
    return first_set == second_set
