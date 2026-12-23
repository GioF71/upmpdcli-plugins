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

import json
import os
import time
from typing import Any


class ThrottledAutoReloadJson:
    def __init__(self, file_path: str, check_interval: float = 2.0):
        self.file_path = file_path
        self.check_interval = check_interval
        self._last_checked: float = 0.0
        self._last_mtime: float = 0.0
        self._cached_data: dict[str, Any] = {}
        self.generation: int = 0
        # Load initially (will default to {} if file is missing)
        self.load()

    def load(self) -> None:
        """Loads the JSON file, or falls back to an empty dict if missing/invalid."""
        self.generation += 1
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data: Any = json.load(f)
            self._last_mtime = os.path.getmtime(self.file_path)
            # The mappings are always objects at the top level. Ignore a file
            # whose top level is, for example, a list or a string: keeping the
            # previous data (or {}) prevents a bad file from breaking callers.
            if isinstance(data, dict):
                self._cached_data = data
        except (FileNotFoundError, OSError):
            self._cached_data = {}
            self._last_mtime = 0.0
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Keep the previous cached data if the JSON is temporarily malformed
            pass

    def get(self) -> dict[str, Any]:
        now = time.time()
        # Only check disk at most once every `check_interval` seconds
        if now - self._last_checked > self.check_interval:
            self._last_checked = now
            try:
                if os.path.exists(self.file_path):
                    current_mtime = os.path.getmtime(self.file_path)
                    if current_mtime > self._last_mtime:
                        self.load()
                else:
                    # If the file was deleted after the program started
                    self._cached_data = {}
                    self._last_mtime = 0.0
            except OSError:
                pass
        return self._cached_data