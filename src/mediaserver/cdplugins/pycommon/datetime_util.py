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


import datetime

# datetime.UTC only exists since Python 3.11, so keep the compatible
# datetime.timezone.utc alias. Centralized here to silence UP017 in one place.
_utc: datetime.timezone = datetime.timezone.utc  # noqa: UP017


def now() -> datetime.datetime:
    return datetime.datetime.now(tz=_utc)

def fromtimestamp(timestamp: float) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(timestamp, tz=_utc)

def get_default_timezone() -> datetime.timezone:
    return _utc
