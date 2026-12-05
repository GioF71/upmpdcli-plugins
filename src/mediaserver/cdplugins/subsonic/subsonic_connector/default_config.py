import os

import libsonic
from dotenv import dotenv_values

from .configuration import Configuration


class DefaultConfigurationException(Exception):
    pass


class DefaultConfiguration(Configuration):

    def __init__(self):
        # custom headers?
        self.__custom_headers: dict[str, str] = {}
        custom_headers_file_name: str | None = self.__getParameter("SUBSONIC_CUSTOM_HEADERS_FILE_NAME")
        if custom_headers_file_name:
            custom_headers: dict[str, str | None] = dotenv_values(custom_headers_file_name)
            self.__custom_headers = {k: v for k, v in custom_headers.items() if v is not None}

    def __getParameter(self, name: str, default: str | None = None) -> str | None:
        return os.getenv(name, default)

    def __getMandatoryParameter(self, name: str, default: str | None = None) -> str:
        v: str | None = self.__getParameter(name=name, default=default)
        if v is None:
            raise DefaultConfigurationException(f"Parameter [{name}] cannot be empty")
        return v

    def getBaseUrl(self) -> str:
        return str(self.__getMandatoryParameter("SUBSONIC_SERVER_URL"))

    def getPort(self) -> int:
        return int(self.__getMandatoryParameter("SUBSONIC_SERVER_PORT"))

    def getServerPath(self) -> str | None:
        return self.__getParameter("SUBSONIC_SERVER_PATH")

    def getUserName(self) -> str:
        return self.__getMandatoryParameter("SUBSONIC_USERNAME")

    def getPassword(self) -> str:
        return self.__getMandatoryParameter("SUBSONIC_PASSWORD")

    def getLegacyAuth(self) -> bool:
        legacy_auth_enabled_str: str | None = self.__getParameter("SUBSONIC_LEGACY_AUTH", "false")
        if legacy_auth_enabled_str is None:
            legacy_auth_enabled_str = self.__getParameter(name="SUBSONIC_LEGACYAUTH")
        if legacy_auth_enabled_str is None:
            legacy_auth_enabled_str = "false"
        if not legacy_auth_enabled_str.lower() in ['true', 'false']:
            raise DefaultConfigurationException("Invalid value for "
                            f"SUBSONIC_LEGACY_AUTH [{legacy_auth_enabled_str}]")
        return legacy_auth_enabled_str == "true"

    def getSalt(self) -> str | None:
        return None

    def getToken(self) -> str | None:
        return None

    def getUserAgent(self) -> str | None:
        return self.__getParameter("SUBSONIC_USER_AGENT")

    def getCustomHeaders(self) -> dict[str, str] | None:
        # return self.__custom_headers
        custom_headers_file_name = self.__getParameter("SUBSONIC_CUSTOM_HEADERS_FILE_NAME")
        # print(f"custom_headers_file_name [{custom_headers_file_name}]")
        if custom_headers_file_name:
            custom_headers: dict[str, str | None] = dotenv_values(custom_headers_file_name)
            # print(f"custom_headers [{custom_headers}]")
            return {k: v for k, v in custom_headers.items() if v is not None}
        return {}

    def getApiVersion(self) -> str:
        return self.__getMandatoryParameter(
            name="SUBSONIC_API_VERSION",
            default=libsonic.API_VERSION)

    def getAppName(self) -> str:
        return self.__getMandatoryParameter("SUBSONIC_APP_NAME", "subsonic-connector")
