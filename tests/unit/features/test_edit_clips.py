# Copyright (C) 2026 jpkrajewski

import pytest

from ofmhelpers.features.edit.clips import Clip, checked
from ofmhelpers.features.refusals import EditRefusedError


def test_a_zero_second_stored_video_is_refused_not_a_server_error():
    clips = [Clip(video="a.mp4", start=0, end=5)]

    with pytest.raises(EditRefusedError, match="Pick at least"):
        checked(clips, [0.0])
