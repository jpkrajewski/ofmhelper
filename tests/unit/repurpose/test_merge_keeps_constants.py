# Copyright (C) 2026 jpkrajewski

from ofmhelpers.media.repurpose.transformations.adjust import AdjustSettings
from ofmhelpers.media.repurpose.transformations.audio import AudioSettings
from ofmhelpers.media.repurpose.transformations.constants import (
    AdjustConstants,
    AudioConstants,
)
from ofmhelpers.media.repurpose.transformations.video import VideoSettings


def test_merging_audio_settings_keeps_the_custom_constants():
    custom = AudioConstants(neutral=frozendict({"volume": 2.0}))
    base = AudioSettings(constants=custom, volume=1.5)

    merged = base.merged(AudioSettings(pitch=0.5))

    assert merged.constants == custom
    assert merged.pitch == 0.5
    assert merged.volume == 1.5


def test_making_audio_settings_stronger_keeps_the_custom_constants():
    custom = AudioConstants(neutral=frozendict({"volume": 2.0}))

    stronger = AudioSettings(constants=custom, volume=3.0).stronger(2.0)

    assert stronger.constants == custom
    assert stronger.volume == 4.0


def test_merging_video_settings_keeps_the_constants_of_the_nested_adjust():
    custom = AdjustConstants(neutral=frozendict({"sharpen": 3.0}))
    base = VideoSettings(zoom=1.01)

    merged = base.merged(
        VideoSettings(adjust=AdjustSettings(constants=custom, sharpen=5.0)),
    )

    assert merged.adjust == AdjustSettings(constants=custom, sharpen=5.0)
    assert merged.adjust is not None
    assert merged.adjust.constants == custom
    assert merged.zoom == 1.01


def test_making_video_settings_stronger_keeps_the_constants_of_the_nested_adjust():
    custom = AdjustConstants(neutral=frozendict({"sharpen": 3.0}))

    stronger = VideoSettings(
        adjust=AdjustSettings(constants=custom, sharpen=5.0),
    ).stronger(2.0)

    assert stronger.adjust is not None
    assert stronger.adjust.constants == custom
    assert stronger.adjust.sharpen == 7.0


def test_merging_video_settings_keeps_the_constants_of_the_base():
    base = VideoSettings()

    merged = base.merged(VideoSettings(zoom=1.02))

    assert merged.constants == base.constants
    assert merged.zoom == 1.02
