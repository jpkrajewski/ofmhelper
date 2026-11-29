# Copyright (C) 2026 jpkrajewski

import math

from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.exceptions import PlanningError
from ofmhelpers.features.clone_long.domain.models import (
    PiecePlan,
    ProviderCapabilities,
    VideoPlan,
    VideoRequest,
)
lazy from ofmhelpers.features.clone_long.pricing import Rate


class VideoPlanner:
    def __init__(self, capabilities: ProviderCapabilities, rate: Rate) -> None:
        self.capabilities = capabilities
        self.rate = rate

    def validate(self, request: VideoRequest) -> None:
        capabilities = self.capabilities
        if request.resolution not in capabilities.supported_resolutions:
            msg = f"{request.resolution} is not offered for this provider"
            raise PlanningError(msg)
        if request.audio and not capabilities.supports_audio:
            msg = "This provider cannot keep the sound"
            raise PlanningError(msg)
        if request.chain and not capabilities.supports_chaining:
            msg = "This provider cannot start a piece from the last frame"
            raise PlanningError(msg)
        if request.duration < capabilities.min_duration:
            msg = f"The video is shorter than {capabilities.min_duration} s"
            raise PlanningError(msg)

    def plan(self, request: VideoRequest) -> VideoPlan:
        self.validate(request)
        lengths = self._lengths(request.duration)
        texts = clone_long_constants()
        if len(lengths) > texts.attempt_slots:
            msg = texts.too_many_pieces.format(
                count=len(lengths),
                most=texts.attempt_slots,
            )
            raise PlanningError(msg)
        pieces: list[PiecePlan] = []
        start = 0.0
        for index, length in enumerate(lengths):
            pieces.append(
                PiecePlan(
                    index=index,
                    start=start,
                    duration=length,
                    provider_duration=self._provider_duration(length),
                ),
            )
            start += length
        total = start
        if abs(total - request.duration) > clone_long_constants().duration_tolerance_s:
            msg = f"The pieces add up to {total:.2f} s, not {request.duration:.2f} s"
            raise PlanningError(msg)
        quote = self.rate.quote(request.duration, request.resolution, len(pieces))
        return VideoPlan(
            pieces=tuple(pieces),
            total_duration=request.duration,
            aspect_ratio=self._aspect_ratio(request),
            estimated_credits=quote.credits,
            estimated_usd=quote.usd,
        )

    def _aspect_ratio(self, request: VideoRequest) -> str:
        ratios = self.capabilities.supported_aspect_ratios
        if not ratios:
            return clone_long_constants().adaptive_ratio
        return request.shape.nearest(list(ratios))

    def _provider_duration(self, length: float) -> int:
        seconds = round(length)
        capabilities = self.capabilities
        if not capabilities.min_duration <= seconds <= capabilities.max_duration:
            msg = (
                f"A {length:.1f} s piece cannot be made: the provider takes "
                f"{capabilities.min_duration}-{capabilities.max_duration} s"
            )
            raise PlanningError(msg)
        return seconds

    def _lengths(self, seconds: float) -> list[float]:
        longest = self.capabilities.max_reference_duration
        if seconds <= longest:
            return [seconds]
        count = math.ceil(seconds / longest)
        front = min(
            float(longest),
            max(float(longest - 1), (seconds - longest) / (count - 1)),
        )
        tail = seconds - front * (count - 1)
        if tail < longest / 3:
            return self._even(seconds, count, longest)
        lengths: list[float] = [front] * (count - 1)
        lengths.append(tail)
        return self._capped(seconds, lengths, longest)

    def _even(self, seconds: float, count: int, longest: int) -> list[float]:
        base, extra = divmod(round(seconds), count)
        lengths: list[float] = []
        for index in range(count):
            length = float(base + (1 if index < extra else 0))
            lengths.append(length)
        return self._capped(seconds, lengths, longest)

    def _capped(
        self,
        seconds: float,
        lengths: list[float],
        longest: int,
    ) -> list[float]:
        start = sum(lengths[:-1])
        lengths[-1] = min(float(longest), seconds - start)
        return lengths
