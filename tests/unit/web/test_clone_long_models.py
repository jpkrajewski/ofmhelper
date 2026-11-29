# Copyright (C) 2026 jpkrajewski

import random

import pytest

from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.exceptions import (
    GenerationTimeoutError,
    PermanentGenerationError,
    PlanningError,
    TransientGenerationError,
    TransitionError,
)
from ofmhelpers.features.clone_long.domain.models import (
    ProviderCapabilities,
    Shape,
    VideoPlan,
    VideoRequest,
)
from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
from ofmhelpers.features.clone_long.domain.retry_policy import RetryDecider, RetryPolicy
from ofmhelpers.features.clone_long.domain.transitions import transitions
from ofmhelpers.features.clone_long.pricing import Quote, Rate
from ofmhelpers.features.clone_pricing.pricing import UnpricedError


def _planner() -> VideoPlanner:
    capabilities = ProviderCapabilities(
        max_reference_duration=15,
        min_duration=1,
        max_duration=15,
        supported_resolutions=("720P",),
        supported_aspect_ratios=("16:9", "9:16"),
        supports_audio=True,
        supports_chaining=True,
        supports_idempotency=False,
    )
    rate = Rate(credits_per_s={"720P": 32.78}, usd_per_credit=0.005)
    return VideoPlanner(capabilities, rate)


def _plan(seconds: float) -> VideoPlan:
    request = VideoRequest(
        provider="kie",
        model="kie:wan/3-0-video",
        prompt="p",
        source_image="/x/face.png",
        source_video="/x/long.mp4",
        width=1920,
        height=1080,
        duration=seconds,
        resolution="720P",
    )
    return _planner().plan(request)


def _lengths(seconds: float) -> list[float]:
    lengths: list[float] = []
    for piece in _plan(seconds).pieces:
        length = round(piece.duration, 3)
        lengths.append(length)
    return lengths


@pytest.mark.parametrize(
    ("seconds", "lengths"),
    [
        (3.0, [3.0]),
        (15.0, [15.0]),
        (15.2, [8.0, 7.2]),
        (20.0, [14.0, 6.0]),
        (32.0, [11.0, 11.0, 10.0]),
        (35.0, [14.0, 14.0, 7.0]),
        (45.0, [15.0, 15.0, 15.0]),
        (50.0, [14.0, 14.0, 14.0, 8.0]),
        (44.6, [14.8, 14.8, 15.0]),
        (71.0, [14.0, 14.0, 14.0, 14.0, 15.0]),
        (600.0, [15.0] * 40),
    ],
)
def test_a_video_splits_into_the_longest_pieces_without_a_sliver(seconds, lengths):
    assert _lengths(seconds) == lengths


@pytest.mark.parametrize("seconds", [15.01, 16, 29.9, 31, 47.3, 61, 89.5, 299.99])
def test_the_pieces_cover_the_video_once_none_over_the_limit(seconds):
    plan = _plan(seconds)

    expected_start = 0.0
    total = 0.0
    for index, piece in enumerate(plan.pieces):
        assert piece.index == index
        assert piece.start == pytest.approx(expected_start)
        assert 15 / 3 - 1e-6 <= piece.duration <= 15
        assert piece.provider_duration == round(piece.duration)
        expected_start = piece.start + piece.duration
        total += piece.duration
    assert total == pytest.approx(seconds)
    assert plan.count == -(-seconds // 15)
    assert plan.total_duration == seconds


def test_a_plan_of_more_pieces_than_attempt_slots_is_refused():
    assert _plan(1500.0).count == 100

    with pytest.raises(PlanningError) as refused:
        _plan(1501.0)

    assert str(refused.value) == (
        "The video needs 101 pieces; at most 100 can be made: pick a shorter one"
    )


def test_a_plan_is_priced_for_the_whole_length_and_shaped_to_the_nearest_ratio():
    plan = _plan(71.0)

    assert (plan.estimated_credits, plan.estimated_usd) == (2327.4, 11.64)
    assert plan.aspect_ratio == "16:9"
    assert plan.usd_of(plan.pieces[0]) == round(11.64 * 14 / 71, 2)


def test_a_price_is_for_the_whole_length_at_the_resolutions_rate():
    rate = Rate(credits_per_s={"720P": 32.78, "1080P": 64.0}, usd_per_credit=0.005)

    quote = rate.quote(71.0, "720P", 5)

    assert quote == Quote(seconds=71.0, pieces=5, credits=2327.4, usd=11.64)
    assert quote.label == "71 s · 5 pieces · $11.64"
    assert rate.quote(71.0, "1080P", 5).usd == 22.72


def test_an_unpriced_resolution_of_a_billable_rate_is_refused_rather_than_free():
    with pytest.raises(UnpricedError, match="No clone price at 720P"):
        Rate(credits_per_s={}, usd_per_credit=0.005).quote(10, "720P", 1)


def test_a_rate_that_bills_nothing_quotes_nothing_at_any_resolution():
    rate = Rate(credits_per_s={}, usd_per_credit=1.0, billable=False)

    assert rate.quote(10, "720P", 1) == Quote(seconds=10, pieces=1, credits=0, usd=0)


def test_one_piece_says_piece():
    assert (
        Quote(seconds=9, pieces=1, credits=1, usd=0.05).label == "9 s · 1 piece · $0.05"
    )


WAN3 = ["16:9", "4:3", "1:1", "3:4", "9:16", "21:9"]


@pytest.mark.parametrize(
    ("size", "ratio"),
    [
        ((1920, 1080), "16:9"),
        ((1280, 720), "16:9"),
        ((1080, 1920), "9:16"),
        ((1080, 1080), "1:1"),
        ((1080, 1350), "3:4"),
        ((2560, 1080), "21:9"),
        ((1440, 1080), "4:3"),
    ],
)
def test_a_shape_asks_for_the_nearest_offered_ratio(size, ratio):
    assert Shape(width=size[0], height=size[1]).nearest(WAN3) == ratio


@pytest.mark.parametrize(
    ("size", "height", "expected"),
    [
        ((1920, 1080), 720, (1280, 720)),
        ((1080, 1920), 1280, (720, 1280)),
        ((1080, 1350), 1024, (818, 1024)),
        ((1280, 720), 721, (1280, 720)),
    ],
)
def test_a_shape_at_a_height_keeps_its_aspect_with_even_sides(size, height, expected):
    sized = Shape(width=size[0], height=size[1]).size_at(height)

    assert (sized.width, sized.height) == expected


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((3840, 2160), Shape(width=1920, height=1080)),
        ((2160, 3840), Shape(width=1080, height=1920)),
        ((1080, 1350), None),
        ((1280, 720), None),
        ((1440, 1800), Shape(width=1080, height=1350)),
        ((4000, 4000), Shape(width=1080, height=1080)),
    ],
)
def test_a_shape_within_a_side_caps_its_short_side_only(size, expected):
    assert Shape(width=size[0], height=size[1]).within(1080) == expected


def test_every_state_has_its_row_in_the_transitions_table():
    table = transitions()

    assert set(table.job) == set(JobState)
    assert set(table.piece) == set(PieceState)
    assert table.job[JobState.SUCCEEDED] == frozenset({JobState.GENERATING})
    assert table.job[JobState.CANCELLED] == frozenset()
    assert table.piece[PieceState.CANCELLED] == frozenset()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (JobState.PENDING, JobState.VALIDATING),
        (JobState.PLANNING, JobState.GENERATING),
        (JobState.GENERATING, JobState.ASSEMBLING),
        (JobState.GENERATING, JobState.RETRY_WAIT),
        (JobState.GENERATING, JobState.REFUSED),
        (JobState.ASSEMBLING, JobState.AWAITING_CONTINUE),
        (JobState.ASSEMBLING, JobState.GENERATING),
        (JobState.AWAITING_CONTINUE, JobState.GENERATING),
        (JobState.GENERATING, JobState.AWAITING_CONTINUE),
        (JobState.REGISTERING, JobState.SUCCEEDED),
        (JobState.RETRY_WAIT, JobState.REGISTERING),
        (JobState.FAILED, JobState.ASSEMBLING),
        (JobState.FAILED, JobState.PENDING),
        (JobState.REFUSED, JobState.GENERATING),
        (JobState.SUCCEEDED, JobState.GENERATING),
    ],
)
def test_a_job_moves_along_an_allowed_transition(before, after):
    transitions().check_job(before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (JobState.PENDING, JobState.GENERATING),
        (JobState.AWAITING_CONTINUE, JobState.SUCCEEDED),
        (JobState.AWAITING_CONTINUE, JobState.FAILED),
        (JobState.SUCCEEDED, JobState.PENDING),
        (JobState.SUCCEEDED, JobState.REGISTERING),
        (JobState.CANCELLED, JobState.PENDING),
        (JobState.REFUSED, JobState.SUCCEEDED),
        (JobState.REFUSED, JobState.PENDING),
        (JobState.REGISTERING, JobState.GENERATING),
    ],
)
def test_a_job_refuses_a_transition_the_table_does_not_list(before, after):
    with pytest.raises(TransitionError, match=f"from {before} to {after}"):
        transitions().check_job(before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (PieceState.PENDING, PieceState.CUTTING),
        (PieceState.CUTTING, PieceState.SUBMITTING),
        (PieceState.SUBMITTING, PieceState.GENERATING),
        (PieceState.GENERATING, PieceState.DOWNLOADING),
        (PieceState.DOWNLOADING, PieceState.SUCCEEDED),
        (PieceState.SUCCEEDED, PieceState.PENDING),
        (PieceState.SUCCEEDED, PieceState.DOWNLOADING),
        (PieceState.RETRY_WAIT, PieceState.GENERATING),
        (PieceState.RETRY_WAIT, PieceState.SUBMITTING),
        (PieceState.REFUSED, PieceState.PENDING),
        (PieceState.FAILED, PieceState.PENDING),
    ],
)
def test_a_piece_moves_along_an_allowed_transition(before, after):
    transitions().check_piece(before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (PieceState.PENDING, PieceState.SUCCEEDED),
        (PieceState.SUBMITTING, PieceState.SUCCEEDED),
        (PieceState.SUCCEEDED, PieceState.SUBMITTING),
        (PieceState.RETRY_WAIT, PieceState.CUTTING),
        (PieceState.REFUSED, PieceState.GENERATING),
        (PieceState.CANCELLED, PieceState.PENDING),
    ],
)
def test_a_piece_refuses_a_transition_the_table_does_not_list(before, after):
    with pytest.raises(TransitionError, match=f"from {before} to {after}"):
        transitions().check_piece(before, after)


class SeededDraws(random.Random):
    def __init__(self, seed: int) -> None:
        super().__init__(seed)
        self.draws: list[float] = []

    def uniform(self, a: float, b: float) -> float:
        draw = super().uniform(a, b)
        self.draws.append(draw)
        return draw


def _decider(policy: RetryPolicy, draws: SeededDraws | None = None) -> RetryDecider:
    rng = SeededDraws(7) if draws is None else draws
    return RetryDecider(policy, (TransientGenerationError,), rng)


def test_a_decider_retries_only_the_errors_it_lists():
    decider = _decider(RetryPolicy(max_attempts=3))

    assert decider.should_retry(GenerationTimeoutError("slow"), 1) is True
    assert decider.should_retry(PermanentGenerationError("bad"), 1) is False
    assert decider.should_retry(ValueError("other"), 1) is False


def test_a_decider_stops_at_its_last_attempt():
    decider = _decider(RetryPolicy(max_attempts=3))
    error = GenerationTimeoutError("slow")

    assert decider.should_retry(error, 2) is True
    assert decider.should_retry(error, 3) is False
    assert decider.should_retry(error, 4) is False


def test_a_deciders_delay_grows_by_its_multiplier_and_stops_at_its_cap():
    decider = _decider(
        RetryPolicy(initial_delay_s=5, multiplier=2, max_delay_s=30, jitter=0),
    )

    delays: list[float] = []
    for attempts in range(6):
        delay = decider.delay(attempts)
        delays.append(delay)

    assert delays == [5, 5, 10, 20, 30, 30]


def test_a_deciders_jitter_stays_within_its_bounds_and_repeats_with_its_seed():
    policy = RetryPolicy(
        initial_delay_s=10,
        multiplier=2,
        max_delay_s=10_000,
        jitter=0.25,
    )
    draws = SeededDraws(7)
    decider = _decider(policy, draws)
    same_seed = _decider(policy)

    delays: list[float] = []
    repeated: list[float] = []
    for round_number in range(24):
        attempts = round_number % 6 + 1
        base = 10 * 2 ** (attempts - 1)
        delay = decider.delay(attempts)
        assert base <= delay <= base * 1.25
        assert delay == base * (1 + draws.draws[-1])
        delays.append(delay)
        again = same_seed.delay(attempts)
        repeated.append(again)

    assert delays == repeated
    assert len(draws.draws) == 24
    assert 0 < max(draws.draws) <= 0.25
