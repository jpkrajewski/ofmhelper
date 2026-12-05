# Copyright (C) 2026 jpkrajewski

from urllib.parse import urlsplit

from ofmhelpers.config import settings
from ofmhelpers.features.farm.constants import farm_constants


class Origins:
    def main(self) -> str:
        parts = urlsplit(settings.web.base_url)
        return f"{parts.scheme}://{parts.netloc}"

    def farm(self) -> str:
        return f"https://{settings.farm.host}"

    def is_write(self, method: str) -> bool:
        return method.upper() not in farm_constants().reads

    def needs_origin(self, method: str, *, socket: bool) -> bool:
        return socket or self.is_write(method)

    def is_farm(self, origin: str | None) -> bool:
        return origin is not None and origin == self.farm()

    def admin_write_allowed(self, origin: str | None) -> bool:
        return origin is not None and origin == self.main()

    def farm_write_allowed(self, origin: str | None, *, browser: bool) -> bool:
        if origin is None:
            return not browser
        return origin == self.farm()
