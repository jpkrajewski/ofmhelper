# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class InstagramConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    profile_flags: dict[str, bool] = {
        "__relay_internal__pv__PolarisCannesGuardianExperience"
        "Enabledrelayprovider": True,
        "__relay_internal__pv__PolarisCASB976ProfileEnabledrelayprovider": False,
        "__relay_internal__pv__PolarisWebSchoolsEnabledrelayprovider": False,
        "__relay_internal__pv__PolarisRepostsConsumptionEnabledrelayprovider": True,
        "__relay_internal__pv__PolarisShortDramaEnabledrelayprovider": True,
    }
    retry_statuses: tuple[int, ...] = (500, 502, 503, 504)
    crawler_ua: str = (
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"
    )
    host: str = "www.instagram.com"
    id_epoch_ms: int = 1314220021721
    id_time_shift: int = 23
    lsd: str = "fake-lsd-token"
    actor: str = "17841400000000000"
    slow_down: str = "Please wait a few minutes before you try again."
    dash_duration: re.Pattern[str] = re.compile(
        r'mediaPresentationDuration="PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?"',
    )
    id_epoch_s: float = 1314220021.721
    models_id_time_shift: int = 23
    pages_lsd: re.Pattern[str] = re.compile(
        r'"LSD",\[\],\{"token":"([^"]+)"|"lsd":"([^"]+)"',
    )
    profile_id: re.Pattern[str] = re.compile(r'"profile_id":"(\d+)"')
    actor_id: re.Pattern[str] = re.compile(r'"actorID":"(\d+)"')
    dtsg: re.Pattern[str] = re.compile(r'"DTSGInitialData",\[\],\{"token":"([^"]+)"')
    page_id: re.Pattern[str] = re.compile(r'"pageID":"([^"]+)"')
    og_profile: str = '<meta property="og:type" content="profile"'
    old_in_a_row: int = 7


@lru_cache(maxsize=1)
def instagram_constants() -> InstagramConstants:
    return InstagramConstants()
