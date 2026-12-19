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

from enum import Enum
from typing import NamedTuple


class _CodecDelimiterStyleData(NamedTuple):
    left: str
    right: str


class CodecDelimiterStyle(Enum):
    SQUARE = _CodecDelimiterStyleData(left="[", right="]")
    ROUND = _CodecDelimiterStyleData(left="(", right=")")

    @property
    def left(self) -> str: return self.value.left

    @property
    def right(self) -> str: return self.value.right
