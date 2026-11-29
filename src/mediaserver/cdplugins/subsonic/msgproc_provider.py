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

import cmdtalkplugin

import config
import constants
import datetime_util

# Func name to method mapper
dispatcher = cmdtalkplugin.Dispatch()


class SimpleMsgProcessor(cmdtalkplugin.Processor):

    def __init__(self, dispatcher):
        super().__init__(dispatcher)
        self.__append_timestamp: bool = config.get_config_param_as_bool(constants.ConfigParam.LOG_WITH_TIMESTAMP)

    def log(self, s, level=2, doexit=0, exitvalue=1):
        if self.__append_timestamp:
            s = f"{datetime_util.now()} {s}"
        super().log(s, level, doexit, exitvalue)


msgproc: SimpleMsgProcessor = SimpleMsgProcessor(dispatcher=dispatcher)
