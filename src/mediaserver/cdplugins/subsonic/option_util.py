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

from typing import Any

from option_key import OptionKey


def get_option(options: dict[str, Any] | None, option_key: OptionKey) -> Any:
    return (options[option_key.get_name()]
            if options and option_key.get_name() in options
            else option_key.get_default_value())


def set_option(options: dict[str, Any], option_key: OptionKey, option_value: Any) -> None:
    if options is not None:
        options[option_key.get_name()] = option_value
