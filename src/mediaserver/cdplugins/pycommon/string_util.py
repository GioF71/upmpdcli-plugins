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
from collections.abc import Iterable

_DELIMITER_PATTERN: re.Pattern[str] = re.compile(r"[/|]+")


def smart_title(text: str | None) -> str:
    if text is None or len(text) == 0:
        return ""
    # Matches words that may include straight (') or curly (’) apostrophes
    return re.sub(
        r"\w+(?:['’]\w+)*",
        lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(),
        text,
    )


def word_initials(
    phrases: Iterable[str],
    initial_length: int = 1,
    uppercase: bool = True) -> set[str]:
    if initial_length < 1:
        raise ValueError("initial_length must be at least 1")
    return {(word.upper() if uppercase else word)[:initial_length]
            for phrase in phrases
            for part in _DELIMITER_PATTERN.split(phrase)
            for word in part.split()}