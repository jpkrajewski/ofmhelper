# Copyright (C) 2026 jpkrajewski

import datetime as dt
import math
import random
from zoneinfo import ZoneInfo

from ofmhelpers.config import settings
from ofmhelpers.media.recorder.models import GeoPoint, PerRecording, Place, Recording

NYC = GeoPoint(latitude=40.7549, longitude=-73.9840, altitude_m=10.0)


def _metres(a: GeoPoint, b: GeoPoint) -> float:
    north = (a.latitude - b.latitude) * 111_320
    east = (a.longitude - b.longitude) * 111_320 * math.cos(math.radians(a.latitude))
    return math.hypot(north, east)


def test_iso6709_is_written_like_an_iphone():
    real = GeoPoint(latitude=-32.953, longitude=-60.6736, altitude_m=29.229)

    assert real.iso6709 == "-32.9530-060.6736+029.229/"
    assert NYC.iso6709 == "+40.7549-073.9840+010.000/"


def test_every_sample_lands_inside_the_jitter_radius_and_accuracy_range():
    place = Place(center=NYC, jitter_m=1500, accuracy_m=(2.0, 2.7))
    rng = random.Random(7)  # noqa: S311 - not cryptography

    samples = [place.sample(rng) for _ in range(500)]

    assert all(_metres(s.point, NYC) <= 1500.01 for s in samples)
    assert all(2.0 <= s.accuracy_m <= 2.7 for s in samples)
    assert len({s.point.iso6709 for s in samples}) > 450


def test_default_place_is_new_york_in_new_york_time():
    cfg = settings.exports

    assert cfg.device_place is not None
    assert cfg.device_place.center == NYC
    assert cfg.device_timezone == "America/New_York"


def test_creation_date_follows_new_york_daylight_saving():
    tz = ZoneInfo("America/New_York")
    summer = Recording(end=dt.datetime(2026, 7, 1, 12, tzinfo=tz), duration_s=10)
    winter = Recording(end=dt.datetime(2026, 1, 1, 12, tzinfo=tz), duration_s=10)

    assert summer.value(PerRecording.CREATION_DATE) == "2026-07-01T11:59:50-0400"
    assert winter.value(PerRecording.CREATION_DATE) == "2026-01-01T11:59:50-0500"


def test_a_sample_east_of_the_antimeridian_wraps_to_the_west():
    center = GeoPoint(latitude=0.0, longitude=179.9999, altitude_m=0.0)

    moved = center.moved(0.0, 1000.0)

    assert -180 <= moved.longitude < -179.9
    assert (
        _metres(moved, GeoPoint(latitude=0.0, longitude=-180.0, altitude_m=0.0)) < 1000
    )


def test_a_sample_west_of_the_antimeridian_wraps_to_the_east():
    center = GeoPoint(latitude=0.0, longitude=-179.9999, altitude_m=0.0)

    moved = center.moved(0.0, -1000.0)

    assert 179.9 < moved.longitude < 180


def test_a_sample_past_the_pole_stays_on_the_globe():
    center = GeoPoint(latitude=89.9999, longitude=10.0, altitude_m=0.0)

    assert center.moved(5000.0, 0.0).latitude == 90.0
    assert center.moved(5000.0, 3000.0).latitude == 90.0


def test_no_place_means_no_location():
    recording = Recording.ending_now(ZoneInfo("America/New_York"), None)

    assert recording.value(PerRecording.LOCATION_ISO6709) is None
    assert recording.value(PerRecording.LOCATION_ACCURACY) is None
